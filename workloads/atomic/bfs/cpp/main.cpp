#include <algorithm>
#include <array>
#include <atomic>
#include <cstdint>
#include <condition_variable>
#include <mutex>
#include <span>
#include <string_view>
#include <thread>
#include <vector>

namespace bfs {

using Bytes = std::span<const uint8_t>;
using Marks = std::vector<std::atomic<uint32_t>>;
static_assert(std::atomic<uint32_t>::is_always_lock_free);

uint32_t word(Bytes data, size_t i) {
    auto p = data.subspan(4 * i);
    return p[0] | uint32_t(p[1]) << 8 | uint32_t(p[2]) << 16 | uint32_t(p[3]) << 24;
}

void emit(std::vector<uint8_t>& out, uint32_t value) {
    for (unsigned i = 0; i < 4; ++i)
        out.push_back(uint8_t(value >> (8 * i)));
}

struct Graph {
    std::vector<uint32_t> offsets, neighbors;

    size_t size() const { return offsets.size() - 1; }
    size_t degree(uint32_t v) const { return offsets[v + 1] - offsets[v]; }
};

struct alignas(64) Batch {
    std::vector<uint32_t> found;
    size_t work = 0;
};

// No data depends on an unseen vertex's mark beyond its occupied bit.
template <bool Parallel>
bool claim(std::atomic<uint32_t>& cell, uint32_t depth) {
    constexpr auto order = std::memory_order_relaxed;
    if (cell.load(order) != 0) return false;
    if constexpr (!Parallel) {
        cell.store(depth, order);
        return true;
    } else {
        uint32_t unseen = 0;
        return cell.compare_exchange_strong(unseen, depth, order);
    }
}

struct Level {
    std::span<const uint32_t> offsets;
    std::span<const uint32_t> neighbors;
    std::span<std::atomic<uint32_t>> marks;
    std::span<const uint32_t> frontier;
    std::span<const uint64_t> bits;
    uint32_t depth;
    bool bottom;

    template <bool Parallel>
    void top_down(unsigned lane, Batch& batch) const {
        constexpr size_t threads = Parallel ? 4 : 1;
        const size_t size = frontier.size();
        const size_t begin = size * lane / threads;
        const size_t end = size * (lane + 1) / threads;
        size_t work = 0;
        // Partition sources; several lanes may race to discover one neighbor.
        for (size_t i = begin; i < end; ++i) {
            const uint32_t u = frontier[i];
            const size_t edge_end = offsets[u + 1];
            for (size_t j = offsets[u]; j < edge_end; ++j) {
                const uint32_t v = neighbors[j];
                if (claim<Parallel>(marks[v], depth)) {
                    batch.found.push_back(v);
                    work += offsets[v + 1] - offsets[v];
                }
            }
        }
        batch.work = work;
    }

    template <bool Parallel>
    void bottom_up(unsigned lane, Batch& batch) const {
        constexpr size_t threads = Parallel ? 4 : 1;
        const size_t n = offsets.size() - 1;
        const size_t begin = n * lane / threads;
        const size_t end = n * (lane + 1) / threads;
        if (begin == end) return;
        constexpr auto order = std::memory_order_relaxed;
        // Partition destinations. Stop at the first neighbor in this level.
        size_t edge_start = offsets[begin];
        for (size_t v = begin; v < end; ++v) {
            const size_t edge_end = offsets[v + 1];
            if (marks[v].load(order) == 0) {
                for (size_t j = edge_start; j < edge_end; ++j) {
                    const uint32_t u = neighbors[j];
                    if ((bits[u / 64] >> (u % 64)) & 1) {
                        if constexpr (!Parallel) {
                            marks[v].store(depth, order);
                            batch.found.push_back(uint32_t(v));
                        } else {
                            uint32_t unseen = 0;
                            if (marks[v].compare_exchange_strong(unseen, depth, order))
                                batch.found.push_back(uint32_t(v));
                        }
                        break;
                    }
                }
            }
            edge_start = edge_end;
        }
    }

    template <bool Parallel>
    void bfs_step(unsigned lane, Batch& batch) const {
        batch.found.clear();
        batch.work = 0;
        if (bottom) bottom_up<Parallel>(lane, batch);
        else top_down<Parallel>(lane, batch);
    }
};

// Exactly two participants per mailbox. A non-null level belongs to the
// worker until it publishes the batch and clears the pointer under the lock.
struct alignas(64) Worker {
    std::mutex mutex;
    std::condition_variable changed;
    std::thread thread;
    const Level* level = nullptr;
    Batch* result = nullptr;
    bool stopping = false;

    void start(const Level& job, Batch& batch) {
        std::lock_guard lock(mutex);
        level = &job;
        result = &batch;
        changed.notify_one();
    }

    void wait() {
        std::unique_lock lock(mutex);
        changed.wait(lock, [&] { return !level; });
    }

    void serve(unsigned lane) {
        std::unique_lock lock(mutex);
        for (;;) {
            changed.wait(lock, [&] { return level || stopping; });
            if (stopping) return;
            lock.unlock();
            level->bfs_step<true>(lane, *result);
            lock.lock();
            level = nullptr;
            changed.notify_one();
        }
    }

    ~Worker() {
        if (thread.joinable()) {
            {
                std::lock_guard lock(mutex);
                stopping = true;
                changed.notify_one();
            }
            thread.join();
        }
    }
};

template <bool Parallel>
void bfs_walk(const Graph& g, uint32_t root, std::span<Worker> workers, std::vector<uint8_t>& out) {
    constexpr unsigned threads = Parallel ? 4 : 1;
    Marks marks(g.size());
    marks[root].store(1, std::memory_order_relaxed);
    std::vector<uint32_t> frontier, histogram;
    frontier.reserve(g.size());
    frontier.push_back(root);
    const auto words = (g.size() + 63) / 64;
    std::vector<uint64_t> bits(words, 0);
    bool used_bits = false;
    std::array<Batch, threads> batches;
    for (auto& b : batches) b.found.reserve(256);
    size_t remaining = g.neighbors.size(), scout = g.degree(root), visited = 0;
    bool bottom = false;
    while (!frontier.empty()) {
        const size_t previous = frontier.size();
        histogram.push_back(uint32_t(previous));
        visited += previous;
        if (scout > remaining / 15) bottom = true;
        if (bottom) {
            if (used_bits) std::fill(bits.begin(), bits.end(), uint64_t{0});
            used_bits = true;
            for (uint32_t v : frontier) bits[v / 64] |= uint64_t(1) << (v % 64);
        } else {
            remaining -= scout;
        }

        const Level level{g.offsets, g.neighbors, marks, frontier, bits,
                          uint32_t(histogram.size() + 1), bottom};
        if constexpr (Parallel) {
            for (size_t i = 0; i < workers.size(); ++i)
                workers[i].start(level, batches[i + 1]);
            level.bfs_step<true>(0, batches[0]);
            for (auto& worker : workers) worker.wait();
        } else {
            (void)workers;
            level.bfs_step<false>(0, batches[0]);
        }

        frontier.clear();
        scout = 0;
        for (unsigned i = 0; i < threads; ++i) {
            const auto& b = batches[i];
            frontier.insert(frontier.end(), b.found.begin(), b.found.end());
            scout += b.work;
        }
        if (bottom && frontier.size() < previous && frontier.size() <= g.size() / 18) {
            bottom = false;
            scout = 1;
        }
    }
    emit(out, root);
    emit(out, uint32_t(g.size() - visited));
    emit(out, uint32_t(histogram.size()));
    for (uint32_t count : histogram) emit(out, count);
}

} // namespace bfs

bool bench_bfs(std::string_view mode, std::span<const uint8_t> input, std::vector<uint8_t>& out) {
    using namespace bfs;
    const bool parallel = mode == "4t" || mode == "4tx8";
    if (!parallel && mode != "1t" && mode != "1tx8" && mode != "decode") return false;
    if (input.size() < 16 || word(input, 0) != 0x31534642) return false;
    const size_t n = word(input, 1), m = word(input, 2), k = word(input, 3);
    if (!n || n > (1 << 22) || m > (1 << 28) || !k || k > 64 ||
        input.size() != 4 * (5 + k + n + m)) return false;
    for (size_t i = 0; i < k; ++i)
        if (word(input, 4 + i) >= n) return false;

    Graph g;
    g.offsets.reserve(n + 1);
    g.neighbors.reserve(m);
    std::array<uint32_t, 1024> buf;
    uint32_t prev = 0;
    for (size_t base = 0; base <= n; base += buf.size()) {
        const size_t count = std::min(buf.size(), n + 1 - base);
        for (size_t j = 0; j < count; ++j) {
            const uint32_t p = word(input, 4 + k + base + j);
            if (p > m || (base + j == 0 ? p != 0 : p < prev)) return false;
            prev = p;
            buf[j] = p;
        }
        g.offsets.insert(g.offsets.end(), buf.begin(), buf.begin() + count);
    }
    if (g.offsets.back() != m) return false;
    for (size_t base = 0; base < m; base += buf.size()) {
        const size_t count = std::min(buf.size(), m - base);
        for (size_t j = 0; j < count; ++j) {
            const uint32_t v = word(input, 5 + k + n + base + j);
            if (v >= n) return false;
            buf[j] = v;
        }
        g.neighbors.insert(g.neighbors.end(), buf.begin(), buf.begin() + count);
    }
    if (mode == "decode") {
        out.insert(out.end(), input.begin(), input.begin() + 16);
        return true;
    }
    const unsigned repeats = mode == "1tx8" || mode == "4tx8" ? 8 : 1;
    if (parallel) {
        std::array<Worker, 3> pool;
        for (size_t i = 0; i < pool.size(); ++i)
            pool[i].thread = std::thread(&Worker::serve, &pool[i], unsigned(i + 1));
        for (unsigned pass = 0; pass < repeats; ++pass)
            for (size_t i = 0; i < k; ++i)
                bfs_walk<true>(g, word(input, 4 + i), pool, out);
    } else {
        for (unsigned pass = 0; pass < repeats; ++pass)
            for (size_t i = 0; i < k; ++i)
                bfs_walk<false>(g, word(input, 4 + i), {}, out);
    }
    return true;
}
