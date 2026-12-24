#include <algorithm>
#include <array>
#include <type_traits>
#include <cstdint>
#include <span>
#include <string_view>
#include <vector>

namespace btree {

constexpr size_t B = 32;
constexpr uint64_t initial = 0xcbf29ce484222325ull;

uint64_t fold(uint64_t h, uint64_t v) {
    return (h ^ v) * 0x100000001b3ull;
}

struct Key16 {
    uint64_t hi, lo;
    bool operator==(const Key16&) const = default;
    bool operator<(const Key16& other) const {
        return hi < other.hi || (hi == other.hi && lo < other.lo);
    }
};

template<class Key>
struct Tree {
    struct Page {
        size_t count, next;
        std::array<Key, B> keys;
        std::array<uint64_t, B> values; // child page IDs in branches
    };

    std::vector<Page> pages;
    size_t root, height, free_head, cursor;

    explicit Tree(size_t limit) {
        pages.reserve(limit / 15 + 18);
        pages.emplace_back(); // null page ID
    }

    static Key make_key(uint64_t rank) {
        const auto suffix = rank * 0x9e3779b1ull;
        if constexpr (std::is_same_v<Key, uint64_t>)
            return (rank << 32) | (suffix & 0xffffffff);
        else
            return {rank >> 8, ((rank & 255) << 56) | (suffix & 0x00ffffffffffffffull)};
    }

    void reset() {
        cursor = 1;
        height = free_head = 0;
        root = allocate();
    }

    size_t allocate() {
        size_t p = free_head;
        if (p) free_head = pages[p].next;
        else {
            p = cursor++;
            if (p == pages.size()) pages.emplace_back();
        }
        pages[p].count = pages[p].next = 0;
        return p;
    }

    void recycle(size_t p) {
        pages[p].next = free_head;
        free_head = p;
    }

    void insert_at(size_t p, size_t i, Key k, uint64_t v) {
        auto& page = pages[p];
        auto shift = [i, n = page.count](auto& a) {
            std::copy_backward(a.begin() + i, a.begin() + n, a.begin() + n + 1);
        };
        shift(page.keys);
        shift(page.values);
        page.keys[i] = k;
        page.values[i] = v;
        ++page.count;
    }

    void remove_at(size_t p, size_t i) {
        auto& page = pages[p];
        auto shift = [i, n = page.count](auto& a) {
            std::copy(a.begin() + i + 1, a.begin() + n, a.begin() + i);
        };
        shift(page.keys);
        shift(page.values);
        --page.count;
    }

    size_t split(size_t p) {
        const size_t r = allocate();
        auto& left = pages[p];
        auto& right = pages[r];
        std::copy_n(left.keys.begin() + B/2, B/2, right.keys.begin());
        std::copy_n(left.values.begin() + B/2, B/2, right.values.begin());
        left.count = right.count = B/2;
        right.next = left.next;
        left.next = r;
        return r;
    }

    // Internal slots hold exact child minima. Use the rightmost minimum
    // <= k to descend, and the first key >= k at a leaf.
    size_t btree_find(size_t p, Key k, bool branch) const {
        size_t lo = 0, hi = pages[p].count;
        while (lo < hi) {
            const size_t m = (lo + hi) / 2;
            const Key q = pages[p].keys[m];
            if (branch ? !(k < q) : q < k) lo = m + 1;
            else hi = m;
        }
        return branch && lo ? lo - 1 : lo;
    }

    size_t leaf(Key k) const {
        size_t p = root;
        for (size_t d = 0; d < height; ++d) p = pages[p].values[btree_find(p, k, true)];
        return p;
    }

    uint64_t get(Key k) const {
        const size_t p = leaf(k);
        const size_t i = btree_find(p, k, false);
        return i < pages[p].count && pages[p].keys[i] == k ? pages[p].values[i] : 0;
    }

    uint64_t btree_put(Key k, uint64_t v) {
        if (pages[root].count == B) {
            const size_t old = root;
            root = allocate();
            insert_at(root, 0, pages[old].keys[0], old);
            ++height;
        }
        size_t p = root;
        for (size_t d = 0; d < height; ++d) {
            const size_t i = btree_find(p, k, true);
            size_t child = pages[p].values[i];
            if (pages[child].count == B) {
                const size_t r = split(child);
                const Key pivot = pages[r].keys[0];
                insert_at(p, i + 1, pivot, r);
                if (!(k < pivot)) child = r;
            }
            if (i == 0 && k < pages[p].keys[0]) pages[p].keys[0] = k;
            p = child;
        }
        const size_t i = btree_find(p, k, false);
        if (i < pages[p].count && pages[p].keys[i] == k) {
            const uint64_t old = pages[p].values[i];
            pages[p].values[i] = v;
            return old;
        }
        insert_at(p, i, k, v);
        return 0;
    }

    void rebalance(size_t parent, size_t i) {
        const size_t j = i ? i - 1 : 0;
        const size_t l = pages[parent].values[j], r = pages[parent].values[j + 1];
        if (pages[l].count + pages[r].count > B - 1) {
            if (i == 0) {
                insert_at(l, pages[l].count, pages[r].keys[0], pages[r].values[0]);
                remove_at(r, 0);
            } else {
                const size_t last = --pages[l].count;
                insert_at(r, 0, pages[l].keys[last], pages[l].values[last]);
            }
            pages[parent].keys[j + 1] = pages[r].keys[0];
        } else {
            const size_t first = pages[l].count;
            std::copy_n(pages[r].keys.begin(), pages[r].count, pages[l].keys.begin() + first);
            std::copy_n(pages[r].values.begin(), pages[r].count, pages[l].values.begin() + first);
            pages[l].count += pages[r].count;
            pages[l].next = pages[r].next;
            recycle(r);
            remove_at(parent, j + 1);
        }
        pages[parent].keys[j] = pages[l].keys[0];
    }

    uint64_t erase(Key k) {
        std::array<size_t, 8> path, slots;
        size_t p = root;
        for (size_t d = 0; d < height; ++d) {
            path[d] = p;
            slots[d] = btree_find(p, k, true);
            p = pages[p].values[slots[d]];
        }
        const size_t i = btree_find(p, k, false);
        if (i == pages[p].count || !(pages[p].keys[i] == k)) return 0;
        const auto old = pages[p].values[i];
        remove_at(p, i);
        for (size_t d = height; d > 0; --d) {
            const size_t parent = path[d-1], pos = slots[d-1];
            if (pages[p].count < B/2) rebalance(parent, pos);
            else {
                if (pages[parent].keys[pos] == pages[p].keys[0]) break;
                pages[parent].keys[pos] = pages[p].keys[0];
                if (pos) break;
            }
            p = parent;
        }
        if (height && pages[root].count == 1) {
            const auto old_root = root;
            root = pages[root].values[0];
            recycle(old_root);
            --height;
        }
        return old;
    }

    uint64_t scan(Key k, size_t limit) const {
        size_t p = leaf(k), i = btree_find(p, k, false);
        uint64_t h = initial;
        while (p && limit) {
            while (i < pages[p].count && limit) {
                h = fold(h, pages[p].values[i++]);
                --limit;
            }
            p = pages[p].next;
            i = 0;
        }
        return h;
    }
};

template<class Key>
bool replay(std::span<const uint8_t> input, std::vector<uint8_t>& out) {
    auto word = [&](size_t i) {
        auto p = input.subspan(4 * i);
        return p[0] | uint32_t(p[1]) << 8 | uint32_t(p[2]) << 16 | uint32_t(p[3]) << 24;
    };
    if (input.size() < 24 || word(0) != 0x32335442) return false;
    const size_t n = word(1), c = word(2), a = word(3), e = word(4), mixed = word(5);
    if (!n || n > 10000000 || e > 1000000 || input.size() != 4 * (6 + n + c + a + e + mixed))
        return false;
    const size_t limit = n + e;
    Tree<Key> tree(limit);
    std::array<uint64_t, 7> sums;
    for (size_t order = 0; order < 2; ++order) {
        tree.reset();
        for (size_t i = 0; i < n; ++i) {
            const auto rank = order ? word(6 + i) : i;
            if (rank >= n || tree.btree_put(tree.make_key(rank), rank + 1)) return false;
        }
        sums[order] = tree.scan(tree.make_key(0), limit);
    }
    size_t index = n, phase = 2;
    for (auto count : {c, a, e, mixed}) {
        auto h = initial;
        for (size_t j = 0; j < count; ++j, ++index) {
            const uint32_t op = word(6 + index);
            const uint32_t rank = op & 0x0fffffff;
            if (rank >= limit) return false;
            const auto k = tree.make_key(rank);
            uint64_t prev;
            switch (op >> 28) {
            case 0: prev = tree.get(k); break;
            case 1: prev = tree.btree_put(k, ((index+1) << 32) | (rank+1)); break;
            case 2: prev = tree.scan(k, 100); break;
            case 3: prev = tree.erase(k); break;
            default: return false;
            }
            h = fold(h, prev);
        }
        sums[phase++] = h;
    }
    sums[6] = tree.scan(tree.make_key(0), limit);
    for (uint64_t h : sums)
        for (unsigned j = 0; j < 8; ++j) out.push_back(uint8_t(h >> (8*j)));
    return true;
}

} // namespace btree

bool bench_btree(std::string_view mode, std::span<const uint8_t> input, std::vector<uint8_t>& out) {
    if (mode == "u64") return btree::replay<uint64_t>(input, out);
    if (mode == "key16") return btree::replay<btree::Key16>(input, out);
    return false;
}
