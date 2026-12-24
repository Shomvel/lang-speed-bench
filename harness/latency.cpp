// Closed-loop latency probe, separate from the wrk throughput run.
// Each file describes one whole batch. A connection has only one in flight.
#include <array>
#include <atomic>
#include <barrier>
#include <bit>
#include <cerrno>
#include <charconv>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <span>
#include <thread>
#include <vector>

#include <arpa/inet.h>
#include <netinet/tcp.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <unistd.h>

namespace {
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
constexpr unsigned max_clients = 16;
constexpr size_t max_payload = 8192;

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
    Payload request, expected;
    sockaddr_in address{};
    Clock::time_point deadline;
    std::atomic<bool> failed{false};
    std::barrier<> start;
    explicit Run(unsigned threads) : deadline(Clock::now() + 10s), start(threads) {}
};

struct Client {
    File socket;
    size_t sent = 0, received = 0;
    bool writing = false;
    Clock::time_point started;
    std::span<uint64_t> samples;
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

    bool send_batch(int poll, const Payload &request) {
        // Include time waiting for writable readiness, not connection setup.
        if (!writing)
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

    bool receive_batch(int poll, const Run &run) {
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
        const auto finished = Clock::now();
        if (received != expected.size || finished <= started || finished > run.deadline ||
            std::memcmp(input.data(), expected.bytes.data(), received) != 0)
            return false;
        auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(finished - started);
        samples.front() = uint64_t(ns.count());
        samples = samples.subspan(1);
        if (samples.empty()) {
            socket.reset();
            return true;
        }
        sent = received = 0;
        return send_batch(poll, run.request);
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

    bool exchange(std::span<Client> clients) {
        for (auto &c : clients)
            if (!c.send_batch(poll.fd, run.request))
                return false;
        size_t active = clients.size();
        while (active) {
            int n = wait();
            if (n <= 0)
                return false;
            for (int i = 0; i < n; ++i) {
                auto *c = static_cast<Client *>(events[i].data.ptr);
                if (c->writing) {
                    if (!c->send_batch(poll.fd, run.request))
                        return false;
                } else if (!c->receive_batch(poll.fd, run)) {
                    return false;
                } else if (c->samples.empty()) {
                    --active;
                }
            }
        }
        return true;
    }
};

void probe(Run &run, size_t count, std::span<uint64_t> samples) {
    std::array<Client, max_clients> slots;
    auto clients = std::span(slots).first(count);
    Worker worker(run);
    bool ready = worker.open(clients, samples);
    if (!ready)
        run.failed = true;
    // Failed workers must also reach the barrier to release their peers.
    run.start.arrive_and_wait();
    if (!run.failed && !worker.exchange(clients))
        run.failed = true;
}

bool number(const char *src, unsigned &value) {
    const char *end = src + std::strlen(src);
    auto result = std::from_chars(src, end, value);
    return result.ec == std::errc() && result.ptr == end && value != 0;
}
} // namespace

int main(int argc, char **argv) {
    unsigned port, threads, connections, batches;
    if (argc != 7 || !number(argv[1], port) || port > 65535 ||
        !number(argv[2], threads) || threads > 4 || !number(argv[3], connections) ||
        connections > max_clients || connections % threads || !number(argv[4], batches) ||
        batches > 16384 / connections)
        return 2;
    Run run(threads);
    run.address.sin_family = AF_INET;
    run.address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    run.address.sin_port = htons(uint16_t(port));
    if (!run.request.load(argv[5]) || !run.expected.load(argv[6]))
        return 2;

    // Each thread owns a contiguous range, then each connection an equal
    // subrange. No sorting, interpolation, warmup or omission correction.
    std::vector<uint64_t> samples(connections * batches);
    std::vector<std::thread> workers;
    const auto per_thread = samples.size() / threads;
    for (unsigned i = 0; i < threads; ++i) {
        auto out = std::span(samples).subspan(i * per_thread, per_thread);
        workers.emplace_back([&, out] { probe(run, connections / threads, out); });
    }
    for (auto &thread : workers)
        thread.join();
    if (run.failed)
        return 1;
    static_assert(std::endian::native == std::endian::little);
    if (std::fwrite(samples.data(), sizeof(uint64_t), samples.size(), stdout) != samples.size() ||
        std::fflush(stdout))
        return 1;
    return 0;
}
