#include <algorithm>
#include <array>
#include <atomic>
#include <cstdint>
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

struct Batch {
    std::vector<uint32_t> found;
    size_t work = 0;
};

// No data depends on an unseen vertex's mark beyond its occupied bit. A join
// publishes the private queues before the next level can read them.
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

Batch bfs_step(const Graph& g, Marks& marks, std::span<const uint32_t> frontier,
               std::span<const uint64_t> bits, uint32_t depth, bool bottom,
               unsigned lane, unsigned threads) {
    const size_t size = bottom ? g.size() : frontier.size();
    const size_t begin = size * lane / threads;
    const size_t end = size * (lane + 1) / threads;
    Batch batch;
    batch.found.reserve(256);
    if (bottom) {
        // Partition destinations. Stop at the first neighbor in this level.
        for (size_t v = begin; v < end; ++v) {
            if (marks[v].load(std::memory_order_relaxed) != 0) continue;
            for (size_t j = g.offsets[v]; j < g.offsets[v + 1]; ++j) {
                const uint32_t u = g.neighbors[j];
                if ((bits[u / 64] >> (u % 64)) & 1) {
                    if (claim(marks[v], depth, threads)) batch.found.push_back(v);
                    break;
                }
            }
        }
    } else {
        // Partition sources; several lanes may race to discover one neighbor.
        for (size_t i = begin; i < end; ++i) {
            const uint32_t u = frontier[i];
            for (size_t j = g.offsets[u]; j < g.offsets[u + 1]; ++j) {
                const uint32_t v = g.neighbors[j];
                if (claim(marks[v], depth, threads)) {
                    batch.found.push_back(v);
                    batch.work += g.degree(v);
                }
            }
        }
    }
    return batch;
}

void bfs_walk(const Graph& g, uint32_t root, unsigned threads, std::vector<uint8_t>& out) {
    Marks marks(g.size());
    marks[root].store(1, std::memory_order_relaxed);
    std::vector<uint32_t> frontier, histogram;
    frontier.reserve(g.size());
    frontier.push_back(root);
    std::vector<uint64_t> bits((g.size() + 63) / 64);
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
        auto run = [&](unsigned lane) {
            batches[lane] = bfs_step(g, marks, frontier, bits, histogram.size() + 1,
                                     bottom, lane, threads);
        };
        std::array<std::thread, 3> workers;
        for (unsigned i = 1; i < threads; ++i)
            workers[i - 1] = std::thread(run, i);
        run(0);
        for (unsigned i = 1; i < threads; ++i) workers[i - 1].join();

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
    const unsigned threads = mode == "1t" ? 1 : mode == "4t" ? 4 : 0;
    if (!threads || input.size() < 16 || word(input, 0) != 0x31534642) return false;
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
    for (size_t i = 0; i < k; ++i)
        bfs_walk(g, word(input, 4 + i), threads, out);
    return true;
}
