#include <array>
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

struct Key {
    uint64_t hi, lo;
    bool operator==(const Key&) const = default;
    bool operator<(const Key& other) const {
        return hi < other.hi || (hi == other.hi && lo < other.lo);
    }
};

struct Tree {
    // Pages contain [count, next, 32 keys, 32 payloads]. A payload is a
    // value in a leaf and a child word-offset in an internal page.
    const size_t width, stride;
    std::vector<uint64_t> a;
    size_t root, height, free_head, cursor;

    Tree(size_t words, size_t limit)
        : width(words), stride(2 + B * (width + 1)), a((limit / 15 + 18) * stride) {
        reset();
    }

    Key make_key(uint64_t rank) const {
        const auto suffix = rank * 0x9e3779b1ull;
        if (width == 1) return {(rank << 32) | (suffix & 0xffffffff), 0};
        return {rank >> 8, ((rank & 255) << 56) | (suffix & 0x00ffffffffffffffull)};
    }

    void reset() {
        cursor = stride;
        height = free_head = 0;
        root = allocate();
    }

    size_t allocate() {
        size_t p = free_head;
        if (p) free_head = a[p+1];
        else {
            p = cursor;
            cursor += stride;
        }
        a[p] = a[p+1] = 0;
        return p;
    }

    void recycle(size_t p) {
        a[p+1] = free_head;
        free_head = p;
    }

    Key key(size_t p, size_t i) const {
        const size_t k = p + 2 + width * i;
        return {a[k], width == 2 ? a[k+1] : 0};
    }

    void set_key(size_t p, size_t i, Key k) {
        const size_t at = p + 2 + width * i;
        a[at] = k.hi;
        if (width == 2) a[at+1] = k.lo;
    }

    size_t slot(size_t p, size_t i) const { return p + stride - B + i; }
    uint64_t value(size_t p, size_t i) const { return a[slot(p, i)]; }

    void copy(size_t dst, size_t i, size_t src, size_t j) {
        set_key(dst, i, key(src, j));
        a[slot(dst, i)] = value(src, j);
    }

    void insert_at(size_t p, size_t i, Key k, uint64_t v) {
        for (size_t j = a[p]; j > i; --j) copy(p, j, p, j-1);
        set_key(p, i, k);
        a[slot(p, i)] = v;
        ++a[p];
    }

    void remove_at(size_t p, size_t i) {
        --a[p];
        for (size_t j = i; j < a[p]; ++j) copy(p, j, p, j+1);
    }

    size_t split(size_t p) {
        const size_t r = allocate();
        for (size_t j = 0; j < B/2; ++j) copy(r, j, p, B/2 + j);
        a[p] = a[r] = B/2;
        a[r+1] = a[p+1];
        a[p+1] = r;
        return r;
    }

    // Internal slots hold exact child minima. Use the rightmost minimum
    // <= k to descend, and the first key >= k at a leaf.
    size_t btree_find(size_t p, Key k, bool branch) const {
        size_t lo = 0, hi = a[p];
        while (lo < hi) {
            const size_t m = (lo + hi) / 2;
            const Key q = key(p, m);
            if (branch ? !(k < q) : q < k) lo = m + 1;
            else hi = m;
        }
        return branch && lo ? lo - 1 : lo;
    }

    size_t leaf(Key k) const {
        size_t p = root;
        for (size_t d = 0; d < height; ++d) p = value(p, btree_find(p, k, true));
        return p;
    }

    uint64_t get(Key k) const {
        const size_t p = leaf(k);
        const size_t i = btree_find(p, k, false);
        return i < a[p] && key(p, i) == k ? value(p, i) : 0;
    }

    uint64_t btree_put(Key k, uint64_t v) {
        if (a[root] == B) {
            const size_t old = root;
            root = allocate();
            insert_at(root, 0, key(old, 0), old);
            ++height;
        }
        size_t p = root;
        for (size_t d = 0; d < height; ++d) {
            const size_t i = btree_find(p, k, true);
            size_t child = value(p, i);
            if (a[child] == B) {
                const size_t r = split(child);
                const Key pivot = key(r, 0);
                insert_at(p, i + 1, pivot, r);
                if (!(k < pivot)) child = r;
            }
            if (i == 0 && k < key(p, 0)) set_key(p, 0, k);
            p = child;
        }
        const size_t i = btree_find(p, k, false);
        if (i < a[p] && key(p, i) == k) {
            const uint64_t old = value(p, i);
            a[slot(p, i)] = v;
            return old;
        }
        insert_at(p, i, k, v);
        return 0;
    }

    void rebalance(size_t parent, size_t i) {
        const size_t j = i ? i - 1 : 0;
        const size_t l = value(parent, j), r = value(parent, j + 1);
        if (a[l] + a[r] > B - 1) {
            if (i == 0) {
                insert_at(l, a[l], key(r, 0), value(r, 0));
                remove_at(r, 0);
            } else {
                const size_t last = --a[l];
                insert_at(r, 0, key(l, last), value(l, last));
            }
            set_key(parent, j + 1, key(r, 0));
        } else {
            const size_t first = a[l];
            for (size_t t = 0; t < a[r]; ++t) copy(l, first + t, r, t);
            a[l] += a[r];
            a[l+1] = a[r+1];
            recycle(r);
            remove_at(parent, j + 1);
        }
        set_key(parent, j, key(l, 0));
    }

    uint64_t erase(Key k) {
        std::array<size_t, 8> path, slots;
        size_t p = root;
        for (size_t d = 0; d < height; ++d) {
            path[d] = p;
            slots[d] = btree_find(p, k, true);
            p = value(p, slots[d]);
        }
        const size_t i = btree_find(p, k, false);
        if (i == a[p] || !(key(p, i) == k)) return 0;
        const auto old = value(p, i);
        remove_at(p, i);
        for (size_t d = height; d > 0; --d) {
            const size_t parent = path[d-1], pos = slots[d-1];
            if (a[p] < B/2) rebalance(parent, pos);
            else {
                if (key(parent, pos) == key(p, 0)) break;
                set_key(parent, pos, key(p, 0));
                if (pos) break;
            }
            p = parent;
        }
        if (height && a[root] == 1) {
            const auto old_root = root;
            root = value(root, 0);
            recycle(old_root);
            --height;
        }
        return old;
    }

    uint64_t scan(Key k, size_t limit) const {
        size_t p = leaf(k), i = btree_find(p, k, false);
        uint64_t h = initial;
        while (p && limit) {
            while (i < a[p] && limit) {
                h = fold(h, value(p, i++));
                --limit;
            }
            p = a[p + 1];
            i = 0;
        }
        return h;
    }
};

} // namespace btree

bool bench_btree(std::string_view mode, std::span<const uint8_t> input, std::vector<uint8_t>& out) {
    using namespace btree;
    if (mode != "u64" && mode != "key16") return false;
    auto word = [&](size_t i) {
        auto p = input.subspan(4 * i);
        return p[0] | uint32_t(p[1]) << 8 | uint32_t(p[2]) << 16 | uint32_t(p[3]) << 24;
    };
    if (input.size() < 24 || word(0) != 0x32335442) return false;
    const size_t n = word(1), c = word(2), a = word(3), e = word(4), mixed = word(5);
    if (!n || n > 10000000 || e > 1000000 || input.size() != 4 * (6 + n + c + a + e + mixed))
        return false;
    const size_t limit = n + e;
    Tree tree(mode == "u64" ? 1 : 2, limit);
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
