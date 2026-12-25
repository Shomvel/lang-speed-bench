#include <algorithm>
#include <array>
#include <cstdint>
#include <span>
#include <string_view>
#include <type_traits>
#include <vector>

namespace btree {

constexpr size_t B = 32;
constexpr uint64_t initial = 0xcbf29ce484222325ull;

inline uint64_t fold(uint64_t h, uint64_t v) noexcept {
    return (h ^ v) * 0x100000001b3ull;
}

struct alignas(16) Key16 {
    uint64_t hi, lo;
    bool operator==(const Key16& o) const noexcept {
        return ((hi ^ o.hi) | (lo ^ o.lo)) == 0;
    }
    bool operator<(const Key16& o) const noexcept {
        return hi != o.hi ? hi < o.hi : lo < o.lo;
    }
};

template<class Key>
struct Tree {
    struct alignas(64) BranchPage {
        std::array<Key, B> keys;
        std::array<uint32_t, B> children;
        uint32_t count;

        void insert_at(size_t i, Key k, uint32_t child) noexcept {
            const size_t n = count;
            std::copy_backward(keys.begin() + i, keys.begin() + n, keys.begin() + n + 1);
            std::copy_backward(children.begin() + i, children.begin() + n, children.begin() + n + 1);
            keys[i] = k;
            children[i] = child;
            count = static_cast<uint32_t>(n + 1);
        }

        void remove_at(size_t i) noexcept {
            const size_t n = count;
            std::copy(keys.begin() + i + 1, keys.begin() + n, keys.begin() + i);
            std::copy(children.begin() + i + 1, children.begin() + n, children.begin() + i);
            count = static_cast<uint32_t>(n - 1);
        }
    };

    struct alignas(64) LeafPage {
        std::array<Key, B> keys;
        std::array<uint64_t, B> values;
        uint32_t count;
        uint32_t next;

        void insert_at(size_t i, Key k, uint64_t v) noexcept {
            const size_t n = count;
            std::copy_backward(keys.begin() + i, keys.begin() + n, keys.begin() + n + 1);
            std::copy_backward(values.begin() + i, values.begin() + n, values.begin() + n + 1);
            keys[i] = k;
            values[i] = v;
            count = static_cast<uint32_t>(n + 1);
        }

        void remove_at(size_t i) noexcept {
            const size_t n = count;
            std::copy(keys.begin() + i + 1, keys.begin() + n, keys.begin() + i);
            std::copy(values.begin() + i + 1, values.begin() + n, values.begin() + i);
            count = static_cast<uint32_t>(n - 1);
        }
    };

    std::vector<LeafPage> leaves;
    std::vector<BranchPage> branches;
    uint32_t root = 0;
    size_t height = 0;
    uint32_t leaf_free = 0, leaf_cursor = 1;
    uint32_t branch_free = 0, branch_cursor = 1;

    explicit Tree(size_t limit) {
        leaves.reserve(limit / 16 + 10);
        leaves.emplace_back(); // null leaf ID
        branches.reserve(limit / 224 + 18);
        branches.emplace_back(); // null branch ID
    }

    static Key make_key(uint64_t rank) noexcept {
        const auto suffix = rank * 0x9e3779b1ull;
        if constexpr (std::is_same_v<Key, uint64_t>)
            return (rank << 32) | (suffix & 0xffffffff);
        else
            return {rank >> 8, ((rank & 255) << 56) | (suffix & 0x00ffffffffffffffull)};
    }

    void reset() {
        leaf_cursor = 1;
        branch_cursor = 1;
        leaf_free = 0;
        branch_free = 0;
        height = 0;
        root = alloc_leaf();
    }

    uint32_t alloc_leaf() {
        uint32_t p = leaf_free;
        if (p) {
            leaf_free = leaves[p].next;
        } else {
            p = leaf_cursor++;
            if (p == leaves.size()) [[unlikely]] leaves.emplace_back();
        }
        leaves[p].count = 0;
        leaves[p].next = 0;
        return p;
    }

    void recycle_leaf(uint32_t p) noexcept {
        leaves[p].next = leaf_free;
        leaf_free = p;
    }

    uint32_t alloc_branch() {
        uint32_t p = branch_free;
        if (p) {
            branch_free = branches[p].children[0];
        } else {
            p = branch_cursor++;
            if (p == branches.size()) [[unlikely]] branches.emplace_back();
        }
        branches[p].count = 0;
        return p;
    }

    void recycle_branch(uint32_t p) noexcept {
        branches[p].children[0] = branch_free;
        branch_free = p;
    }

    uint32_t split_leaf(uint32_t p) {
        const uint32_t r = alloc_leaf();
        auto& left = leaves[p];
        auto& right = leaves[r];
        std::copy_n(left.keys.begin() + B / 2, B / 2, right.keys.begin());
        std::copy_n(left.values.begin() + B / 2, B / 2, right.values.begin());
        left.count = B / 2;
        right.count = B / 2;
        right.next = left.next;
        left.next = r;
        return r;
    }

    uint32_t split_branch(uint32_t p) {
        const uint32_t r = alloc_branch();
        auto& left = branches[p];
        auto& right = branches[r];
        std::copy_n(left.keys.begin() + B / 2, B / 2, right.keys.begin());
        std::copy_n(left.children.begin() + B / 2, B / 2, right.children.begin());
        left.count = B / 2;
        right.count = B / 2;
        return r;
    }

    // Internal slots hold exact child minima: rightmost minimum <= k.
    static size_t find_branch(const BranchPage& page, Key k) noexcept {
        size_t lo = 0, hi = page.count;
        while (lo < hi) {
            const size_t m = (lo + hi) >> 1;
            if (!(k < page.keys[m])) lo = m + 1;
            else hi = m;
        }
        return lo ? lo - 1 : 0;
    }

    // Leaf slots hold ordered keys: first key >= k.
    static size_t find_leaf(const LeafPage& page, Key k) noexcept {
        size_t lo = 0, hi = page.count;
        while (lo < hi) {
            const size_t m = (lo + hi) >> 1;
            if (page.keys[m] < k) lo = m + 1;
            else hi = m;
        }
        return lo;
    }

    uint32_t leaf(Key k) const noexcept {
        uint32_t p = root;
        for (size_t d = 0; d < height; ++d) {
            const auto& page = branches[p];
            p = page.children[find_branch(page, k)];
        }
        return p;
    }

    uint64_t get(Key k) const noexcept {
        const auto& page = leaves[leaf(k)];
        const size_t i = find_leaf(page, k);
        return i < page.count && page.keys[i] == k ? page.values[i] : 0;
    }

    uint64_t btree_put(Key k, uint64_t v) {
        if (height == 0) {
            if (leaves[root].count == B) [[unlikely]] {
                const uint32_t old = root;
                const Key first = leaves[old].keys[0];
                root = alloc_branch();
                branches[root].keys[0] = first;
                branches[root].children[0] = old;
                branches[root].count = 1;
                height = 1;
            }
        } else if (branches[root].count == B) [[unlikely]] {
            const uint32_t old = root;
            const Key first = branches[old].keys[0];
            root = alloc_branch();
            branches[root].keys[0] = first;
            branches[root].children[0] = old;
            branches[root].count = 1;
            ++height;
        }

        uint32_t p = root;
        if (height > 0) {
            for (size_t d = 1; d < height; ++d) {
                const size_t i = find_branch(branches[p], k);
                if (i == 0 && k < branches[p].keys[0]) branches[p].keys[0] = k;
                uint32_t child = branches[p].children[i];
                if (branches[child].count == B) [[unlikely]] {
                    const uint32_t r = split_branch(child);
                    const Key pivot = branches[r].keys[0];
                    branches[p].insert_at(i + 1, pivot, r);
                    if (!(k < pivot)) child = r;
                }
                p = child;
            }
            const size_t i = find_branch(branches[p], k);
            if (i == 0 && k < branches[p].keys[0]) branches[p].keys[0] = k;
            uint32_t child = branches[p].children[i];
            if (leaves[child].count == B) [[unlikely]] {
                const uint32_t r = split_leaf(child);
                const Key pivot = leaves[r].keys[0];
                branches[p].insert_at(i + 1, pivot, r);
                if (!(k < pivot)) child = r;
            }
            p = child;
        }

        auto& page = leaves[p];
        const size_t i = find_leaf(page, k);
        if (i < page.count && page.keys[i] == k) {
            const uint64_t old = page.values[i];
            page.values[i] = v;
            return old;
        }
        page.insert_at(i, k, v);
        return 0;
    }

    void rebalance_leaf(uint32_t parent_id, size_t i) noexcept {
        auto& parent = branches[parent_id];
        const size_t j = i ? i - 1 : 0;
        const uint32_t l = parent.children[j], r = parent.children[j + 1];
        auto& left = leaves[l];
        auto& right = leaves[r];
        if (left.count + right.count >= B) {
            if (i == 0) {
                left.insert_at(left.count, right.keys[0], right.values[0]);
                right.remove_at(0);
            } else {
                const size_t last = --left.count;
                right.insert_at(0, left.keys[last], left.values[last]);
            }
            parent.keys[j + 1] = right.keys[0];
        } else {
            const size_t first = left.count;
            std::copy_n(right.keys.begin(), right.count, left.keys.begin() + first);
            std::copy_n(right.values.begin(), right.count, left.values.begin() + first);
            left.count += right.count;
            left.next = right.next;
            recycle_leaf(r);
            parent.remove_at(j + 1);
        }
        parent.keys[j] = left.keys[0];
    }

    void rebalance_branch(uint32_t parent_id, size_t i) noexcept {
        auto& parent = branches[parent_id];
        const size_t j = i ? i - 1 : 0;
        const uint32_t l = parent.children[j], r = parent.children[j + 1];
        auto& left = branches[l];
        auto& right = branches[r];
        if (left.count + right.count >= B) {
            if (i == 0) {
                left.insert_at(left.count, right.keys[0], right.children[0]);
                right.remove_at(0);
            } else {
                const size_t last = --left.count;
                right.insert_at(0, left.keys[last], left.children[last]);
            }
            parent.keys[j + 1] = right.keys[0];
        } else {
            const size_t first = left.count;
            std::copy_n(right.keys.begin(), right.count, left.keys.begin() + first);
            std::copy_n(right.children.begin(), right.count, left.children.begin() + first);
            left.count += right.count;
            recycle_branch(r);
            parent.remove_at(j + 1);
        }
        parent.keys[j] = left.keys[0];
    }

    uint64_t erase(Key k) noexcept {
        std::array<uint32_t, 8> path, slots;
        uint32_t p = root;
        for (size_t d = 0; d < height; ++d) {
            const auto& page = branches[p];
            const size_t s = find_branch(page, k);
            path[d] = p;
            slots[d] = static_cast<uint32_t>(s);
            p = page.children[s];
        }
        auto& leaf_page = leaves[p];
        const size_t i = find_leaf(leaf_page, k);
        if (i == leaf_page.count || !(leaf_page.keys[i] == k)) return 0;
        const uint64_t old = leaf_page.values[i];
        leaf_page.remove_at(i);

        if (height > 0) {
            size_t d = height - 1;
            uint32_t parent = path[d];
            size_t pos = slots[d];
            bool climb = true;
            if (leaf_page.count < B / 2) {
                rebalance_leaf(parent, pos);
            } else {
                const Key first = leaf_page.keys[0];
                if (branches[parent].keys[pos] == first) {
                    climb = false;
                } else {
                    branches[parent].keys[pos] = first;
                    if (pos) climb = false;
                }
            }
            if (climb) {
                p = parent;
                while (d > 0) {
                    --d;
                    parent = path[d];
                    pos = slots[d];
                    if (branches[p].count < B / 2) {
                        rebalance_branch(parent, pos);
                    } else {
                        const Key first = branches[p].keys[0];
                        if (branches[parent].keys[pos] == first) break;
                        branches[parent].keys[pos] = first;
                        if (pos) break;
                    }
                    p = parent;
                }
            }
            if (branches[root].count == 1) {
                const uint32_t old_root = root;
                root = branches[old_root].children[0];
                recycle_branch(old_root);
                --height;
            }
        }
        return old;
    }

    uint64_t scan(Key k, size_t limit) const noexcept {
        uint32_t p = leaf(k);
        size_t i = find_leaf(leaves[p], k);
        uint64_t h = initial;
        while (p && limit) {
            const auto& page = leaves[p];
            const size_t avail = page.count - i;
            const size_t take = avail < limit ? avail : limit;
            const uint64_t* vals = page.values.data() + i;
            for (size_t j = 0; j < take; ++j) h = fold(h, vals[j]);
            limit -= take;
            p = page.next;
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
            case 1: prev = tree.btree_put(k, ((index + 1) << 32) | (rank + 1)); break;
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
        for (unsigned j = 0; j < 8; ++j) out.push_back(uint8_t(h >> (8 * j)));
    return true;
}

} // namespace btree

bool bench_btree(std::string_view mode, std::span<const uint8_t> input, std::vector<uint8_t>& out) {
    if (mode == "u64") return btree::replay<uint64_t>(input, out);
    if (mode == "key16") return btree::replay<btree::Key16>(input, out);
    return false;
}
