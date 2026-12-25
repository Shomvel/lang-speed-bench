// Closed-loop probe. Time throughput and latency in separate invocations.
// Each file describes one whole batch. A connection has only one in flight.
#include <array>
#include <atomic>
#include <bit>
#include <cerrno>
#include <charconv>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <latch>
#include <span>
#include <thread>
#include <vector>

#include <arpa/inet.h>
#include <netinet/tcp.h>
#include <sched.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <unistd.h>

namespace {
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
constexpr unsigned max_clients = 128;
constexpr size_t max_payload = 8192;
constexpr auto window = 2s;

uint64_t process_cpu_ns(clockid_t id = CLOCK_PROCESS_CPUTIME_ID) {
    timespec ts{};
    if (clock_gettime(id, &ts))
        return 0;
    return uint64_t(ts.tv_sec) * 1'000'000'000 + uint64_t(ts.tv_nsec);
}

struct Payload {
    std::array<char, max_payload + 1> bytes;
    size_t size;

    bool load(const char *path) {
        FILE *file = std::fopen(path, "rb");
        if (!file)
            return false;
        size = std::fread(bytes.data(), 1, bytes.size(), file);
        bool ok = size && size <= max_payload && std::feof(file) && !std::ferror(file);
        return std::fclose(file) == 0 && ok;
    }
};

struct File {
    int fd = -1;
    File() = default;
    File(const File &) = delete;
    File &operator=(const File &) = delete;
    ~File() { reset(); }
    void reset() {
        if (fd >= 0)
            ::close(fd);
        fd = -1;
    }
};

struct Run {
    std::array<int, 4> cpus{};
    Payload request, expected;
    sockaddr_in address{};
    const Clock::time_point deadline = Clock::now() + 10s;
    Clock::time_point cutoff;
    std::atomic<bool> failed{false};
    std::latch ready, start{1};
    explicit Run(unsigned threads) : ready(threads) {}
};

struct Client {
    File socket;
    size_t sent = 0, received = 0;
    bool writing = false;
    Clock::time_point started;
    std::span<uint64_t> samples;
    unsigned warmups = 0;
    // The extra byte also catches a response longer than the fixture.
    std::array<char, max_payload + 1> input;

    bool interest(int poll, int op, uint32_t mask) {
        epoll_event event{};
        event.data.ptr = this;
        event.events = mask;
        return epoll_ctl(poll, op, socket.fd, &event) == 0;
    }

    bool connect(int poll, const sockaddr_in &address) {
        socket.fd = ::socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
        const int yes = 1;
        if (socket.fd < 0 ||
            setsockopt(socket.fd, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof(yes)))
            return false;
        if (::connect(socket.fd, reinterpret_cast<const sockaddr *>(&address),
                      sizeof(address)) && errno != EINPROGRESS)
            return false;
        return interest(poll, EPOLL_CTL_ADD, EPOLLOUT | EPOLLONESHOT);
    }

    bool connected() {
        int code = 0;
        socklen_t len = sizeof(code);
        return !getsockopt(socket.fd, SOL_SOCKET, SO_ERROR, &code, &len) && code == 0;
    }

    template<bool throughput>
    bool send_batch(int poll, const Payload &request) {
        // Include time waiting for writable readiness, not connection setup.
        if (!throughput && !writing)
            started = Clock::now();
        while (sent < request.size) {
            auto n = ::send(socket.fd, request.bytes.data() + sent, request.size - sent,
                            MSG_NOSIGNAL);
            if (n < 0 && errno == EINTR)
                continue;
            if (n < 0 && errno == EAGAIN) {
                if (writing)
                    return true;
                writing = true;
                return interest(poll, EPOLL_CTL_MOD, EPOLLOUT);
            }
            if (n <= 0)
                return false;
            sent += size_t(n);
        }
        if (!writing)
            return true;
        writing = false;
        return interest(poll, EPOLL_CTL_MOD, EPOLLIN);
    }

    template<bool throughput>
    bool receive_batch(int poll, const Run &run, uint64_t &completed) {
        const auto &expected = run.expected;
        while (received < expected.size) {
            auto n = ::recv(socket.fd, input.data() + received, expected.size + 1 - received, 0);
            if (n < 0 && errno == EINTR)
                continue;
            if (n < 0 && errno == EAGAIN)
                return true;
            if (n <= 0)
                return false;
            received += size_t(n);
        }
        // Preserve the latency timestamp at the final recv. Throughput includes
        // verification and takes one timestamp per batch, not one per syscall.
        if constexpr (!throughput) {
            const auto finished = Clock::now();
            if (finished <= started || finished > run.deadline)
                return false;
            if (warmups) {
                --warmups;
            } else {
                auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(finished - started);
                samples.front() = uint64_t(ns.count());
                samples = samples.subspan(1);
            }
        }
        if (received != expected.size ||
            std::memcmp(input.data(), expected.bytes.data(), received) != 0)
            return false;
        if constexpr (throughput) {
            const auto finished = Clock::now();
            if (finished > run.deadline)
                return false;
            if (finished >= run.cutoff) {
                // A late batch must still be read in full and match the wire oracle.
                socket.reset();
                return true;
            }
            ++completed;
        } else if (samples.empty()) {
            socket.reset();
            return true;
        }
        sent = received = 0;
        return send_batch<throughput>(poll, run.request);
    }
};

struct Worker {
    Run &run;
    File poll;
    std::array<epoll_event, max_clients> events;

    explicit Worker(Run &run) : run(run) {}

    int wait() {
        while (!run.failed.load()) {
            auto remaining = run.deadline - Clock::now();
            if (remaining <= 0s)
                break;
            auto ms = std::chrono::ceil<std::chrono::milliseconds>(remaining);
            int n = epoll_wait(poll.fd, events.data(), max_clients, int(ms.count()));
            if (n < 0 && errno == EINTR)
                continue;
            return n;
        }
        return -1;
    }

    bool open(std::span<Client> clients, std::span<uint64_t> samples) {
        poll.fd = epoll_create1(EPOLL_CLOEXEC);
        if (poll.fd < 0)
            return false;
        const size_t count = samples.size() / clients.size();
        for (auto &c : clients) {
            c.samples = samples.first(count);
            samples = samples.subspan(count);
            if (!c.connect(poll.fd, run.address))
                return false;
        }
        size_t pending = clients.size();
        while (pending) {
            int n = wait();
            if (n <= 0)
                return false;
            for (int i = 0; i < n; ++i) {
                auto *client = static_cast<Client *>(events[i].data.ptr);
                if (!client->connected())
                    return false;
                --pending;
            }
        }
        for (auto &c : clients)
            if (!c.interest(poll.fd, EPOLL_CTL_MOD, EPOLLIN))
                return false;
        return true;
    }

    template<bool throughput>
    bool exchange(std::span<Client> clients, uint64_t &completed) {
        for (auto &c : clients)
            if (!c.send_batch<throughput>(poll.fd, run.request))
                return false;
        size_t active = clients.size();
        while (active) {
            int n = wait();
            if (n <= 0)
                return false;
            for (int i = 0; i < n; ++i) {
                auto *c = static_cast<Client *>(events[i].data.ptr);
                if (c->writing) {
                    if (!c->send_batch<throughput>(poll.fd, run.request))
                        return false;
                } else if (!c->receive_batch<throughput>(poll.fd, run, completed)) {
                    return false;
                } else if (c->socket.fd < 0) {
                    --active;
                }
            }
        }
        return true;
    }
};

void probe(Run &run, unsigned lane, size_t count, unsigned warmups,
           std::span<uint64_t> samples, uint64_t &total) {
    cpu_set_t mask;
    CPU_ZERO(&mask);
    CPU_SET(run.cpus[lane], &mask);
    std::vector<Client> clients(count);
    for (auto &c : clients)
        c.warmups = warmups;
    Worker worker(run);
    if (sched_setaffinity(0, sizeof(mask), &mask) || !worker.open(clients, samples))
        run.failed = true;
    // Signal even on setup failure, so the main thread can always open the gate.
    run.ready.count_down();
    run.start.wait();
    if (run.failed)
        return;
    uint64_t completed = 0;
    bool ok = samples.empty() ? worker.exchange<true>(clients, completed)
                              : worker.exchange<false>(clients, completed);
    if (!ok)
        run.failed = true;
    total = completed;
}

bool number(const char *src, unsigned &value) {
    const char *end = src + std::strlen(src);
    auto result = std::from_chars(src, end, value);
    return result.ec == std::errc() && result.ptr == end && value != 0;
}
} // namespace

int main(int argc, char **argv) {
    if (argc != 7 && argc != 8 && argc != 11)
        return 2;
    const bool throughput = std::strcmp(argv[4], "throughput") == 0;
    unsigned port, threads, connections, batches = 0, warmups = 0;
    if (!throughput && (argc != 8 || !number(argv[7], warmups) || warmups > 16384))
        return 2;
    // runtime-v1 passes one PID per listener. Read process clocks around
    // the client window, excluding VM startup, connection setup and drain.
    std::array<clockid_t, 4> server_clocks{};
    std::array<uint64_t, 4> server_start{};
    const int servers = throughput ? argc - 7 : 0;
    for (int i = 0; i < servers; ++i) {
        unsigned pid;
        if (!number(argv[7 + i], pid) || pid > INT32_MAX ||
            clock_getcpuclockid(static_cast<pid_t>(pid), &server_clocks[i]))
            return 2;
    }
    if (!number(argv[1], port) || port > 65535 ||
        !number(argv[2], threads) || threads > 4 || !number(argv[3], connections) ||
        connections > max_clients || connections % threads ||
        (!throughput && (!number(argv[4], batches) || batches > 16384 / connections)))
        return 2;
    Run run(threads);
    // taskset supplies 4-7 in scored runs and a mapped set in dev mode.
    cpu_set_t allowed;
    if (sched_getaffinity(0, sizeof(allowed), &allowed))
        return 1;
    unsigned found = 0;
    for (int i = 0; i < CPU_SETSIZE && found < threads; ++i)
        if (CPU_ISSET(i, &allowed))
            run.cpus[found++] = i;
    if (!found)
        return 1;
    for (unsigned i = found; i < threads; ++i)
        run.cpus[i] = run.cpus[i % found];
    run.address.sin_family = AF_INET;
    run.address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    run.address.sin_port = htons(uint16_t(port));
    if (!run.request.load(argv[5]) || !run.expected.load(argv[6]))
        return 2;

    // Each thread owns a contiguous range, then each connection an equal
    // subrange. Validate but discard the first warmup batches on each socket.
    std::vector<uint64_t> samples(connections * batches);
    std::array<uint64_t, 4> completed{};
    std::vector<std::thread> workers;
    const auto per_thread = samples.size() / threads;
    for (unsigned i = 0; i < threads; ++i) {
        auto out = std::span(samples).subspan(i * per_thread, per_thread);
        workers.emplace_back([&, out, i] { probe(run, i, connections / threads, warmups, out, completed[i]); });
    }
    run.ready.wait();
    for (int i = 0; i < servers; ++i)
        server_start[i] = process_cpu_ns(server_clocks[i]);
    const auto cpu_start = throughput ? process_cpu_ns() : 0;
    run.cutoff = Clock::now() + window;
    run.start.count_down();
    if (throughput && !run.failed)
        std::this_thread::sleep_until(run.cutoff);
    const auto cpu_end = throughput ? process_cpu_ns() : 0;
    uint64_t server_cpu = 0;
    for (int i = 0; i < servers; ++i) {
        const auto end = process_cpu_ns(server_clocks[i]);
        if (!server_start[i] || end < server_start[i])
            run.failed = true;
        else
            server_cpu += end - server_start[i];
    }
    for (auto &thread : workers)
        thread.join();
    if (run.failed)
        return 1;
    if (throughput) {
        unsigned long long count = 0;
        for (auto n : completed)
            count += n;
        if (!count || !cpu_start || cpu_end <= cpu_start)
            return 1;
        const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(window);
        if (std::printf("%llu %lld %llu", count, static_cast<long long>(ns.count()),
                        static_cast<unsigned long long>(cpu_end - cpu_start)) < 0 ||
            (servers && std::printf(" %llu", static_cast<unsigned long long>(server_cpu)) < 0) ||
            std::putchar('\n') == EOF || std::fflush(stdout))
            return 1;
        return 0;
    }
    static_assert(std::endian::native == std::endian::little);
    if (std::fwrite(samples.data(), sizeof(uint64_t), samples.size(), stdout) != samples.size() ||
        std::fflush(stdout))
        return 1;
    return 0;
}
