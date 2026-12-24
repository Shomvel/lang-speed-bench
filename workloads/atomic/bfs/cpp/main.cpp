#include <algorithm>
#include <array>
#include <atomic>
#include <cstdint>
#include <condition_variable>
#include <memory>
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
bool claim(std::atomic<uint32_t>& cell, uint32_t depth, unsigned threads) {
    constexpr auto order = std::memory_order_relaxed;
    if (cell.load(order) != 0) return false;
    if (threads == 1) {
        cell.store(depth, order);
        return true;
    }
    uint32_t unseen = 0;
    return cell.compare_exchange_strong(unseen, depth, order);
}

struct Level {
    const Graph& g;
    Marks& marks;
    std::span<const uint32_t> frontier;
    std::span<const uint64_t> bits;
    uint32_t depth;
    bool bottom;
    unsigned threads;

    Batch bfs_step(unsigned lane) const;
};

Batch Level::bfs_step(unsigned lane) const {
    const auto* offsets = g.offsets.data();
    const auto* neighbors = g.neighbors.data();
    auto* cells = marks.data();
    const auto queue = frontier;
    const auto bitmap = bits;
    const auto distance = depth;
    const auto lanes = threads;
    const size_t size = bottom ? g.size() : frontier.size();
    const size_t begin = size * lane / threads;
    const size_t end = size * (lane + 1) / threads;
    Batch batch;
    batch.found.reserve(256);
    if (bottom) {
        // Partition destinations. Stop at the first neighbor in this level.
        for (size_t v = begin; v < end; ++v) {
            if (cells[v].load(std::memory_order_relaxed) != 0) continue;
            const size_t edge_end = offsets[v + 1];
            for (size_t j = offsets[v]; j < edge_end; ++j) {
                const uint32_t u = neighbors[j];
                if ((bitmap[u / 64] >> (u % 64)) & 1) {
                    if (claim(cells[v], distance, lanes)) batch.found.push_back(v);
                    break;
                }
            }
        }
    } else {
        // Partition sources; several lanes may race to discover one neighbor.
        for (size_t i = begin; i < end; ++i) {
            const uint32_t u = queue[i];
            const size_t edge_end = offsets[u + 1];
            for (size_t j = offsets[u]; j < edge_end; ++j) {
                const uint32_t v = neighbors[j];
                if (claim(cells[v], distance, lanes)) {
                    batch.found.push_back(v);
                    batch.work += offsets[v + 1] - offsets[v];
                }
            }
        }
    }
    return batch;
}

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
            *result = level->bfs_step(lane);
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

void bfs_walk(const Graph& g, uint32_t root, std::span<Worker> workers, std::vector<uint8_t>& out) {
    const unsigned threads = workers.size() + 1;
    Marks marks(g.size());
    marks[root].store(1, std::memory_order_relaxed);
    std::vector<uint32_t> frontier, histogram;
    frontier.reserve(g.size());
    frontier.push_back(root);
    const auto words = (g.size() + 63) / 64;
    auto storage = std::make_unique_for_overwrite<uint64_t[]>(words);
    std::span<uint64_t> bits(storage.get(), words);
    size_t remaining = g.neighbors.size(), scout = g.degree(root), visited = 0;
    bool bottom = false;
    while (!frontier.empty()) {
        const size_t previous = frontier.size();
        histogram.push_back(previous);
        visited += previous;
        if (scout > remaining / 15) bottom = true;
        if (bottom) {
            std::fill(bits.begin(), bits.end(), 0);
            for (uint32_t v : frontier) bits[v / 64] |= uint64_t(1) << (v % 64);
        } else {
            remaining -= scout;
        }

        std::array<Batch, 4> batches;
        const Level level{g, marks, frontier, bits, uint32_t(histogram.size() + 1), bottom, threads};
        for (size_t i = 0; i < workers.size(); ++i)
            workers[i].start(level, batches[i + 1]);
        batches[0] = level.bfs_step(0);
        for (auto& worker : workers) worker.wait();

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
    emit(out, g.size() - visited);
    emit(out, histogram.size());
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
    for (size_t i = 0; i <= n; ++i) {
        auto p = word(input, 4 + k + i);
        if (p > m || (i == 0 ? p != 0 : p < g.offsets.back())) return false;
        g.offsets.push_back(p);
    }
    if (g.offsets.back() != m) return false;
    for (size_t i = 0; i < m; ++i) {
        auto v = word(input, 5 + k + n + i);
        if (v >= n) return false;
        g.neighbors.push_back(v);
    }
    if (mode == "decode") {
        out.insert(out.end(), input.begin(), input.begin() + 16);
        return true;
    }
    std::array<Worker, 3> pool;
    auto workers = std::span(pool).first(parallel ? 3 : 0);
    for (size_t i = 0; i < workers.size(); ++i)
        workers[i].thread = std::thread(&Worker::serve, &workers[i], i + 1);
    const unsigned repeats = mode == "1tx8" || mode == "4tx8" ? 8 : 1;
    for (unsigned pass = 0; pass < repeats; ++pass)
        for (size_t i = 0; i < k; ++i)
            bfs_walk(g, word(input, 4 + i), workers, out);
    return true;
}
