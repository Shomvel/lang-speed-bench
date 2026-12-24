#pragma once
#include "index.hpp"
#include <limits>
namespace mini_uv {
constexpr size_t none = std::numeric_limits<size_t>::max();
struct Term {
    size_t pkg;
    uint64_t mask;
};
struct Change {
    size_t pkg, previous;
    uint64_t before;
    size_t cause, level;
};
struct Trail {
    vector<uint64_t> domains, expanded;
    vector<size_t> touched;
    vector<uint8_t> seen;
    vector<size_t> heads;
    vector<Change> history;
    size_t level = 0;

    explicit Trail(const Index &db)
        : expanded(db.packages.size()), seen(db.packages.size()),
          heads(db.packages.size(), none) {
        domains.reserve(db.packages.size());
        for (const auto &p : db.packages)
            domains.push_back(p.universe());
    }
    void assign(size_t p, uint64_t mask, size_t cause) {
        if (!seen[p]) {
            touched.push_back(p);
            seen[p] = 1;
        }
        history.push_back({p, heads[p], domains[p], cause, level});
        heads[p] = history.size() - 1;
        domains[p] = mask;
    }
    void backtrack(size_t target) {
        while (!history.empty() && history.back().level > target) {
            auto h = history.back();
            history.pop_back();
            domains[h.pkg] = h.before;
            heads[h.pkg] = h.previous;
        }
        level = target;
    }

    // Find the first assignment that made the term hold, not necessarily
    // the most recent assignment of the package.
    size_t satisfier(Term t) const {
        for (auto i = heads[t.pkg]; i != none; i = history[i].previous)
            if (history[i].before & ~t.mask)
                return i;
        return none;
    }
    size_t choose() const {
        size_t best = none;
        for (auto p : touched) {
            auto m = domains[p];
            if ((m & 1) || (!(m & (m - 1)) && (expanded[p] & m)))
                continue;
            best = std::min(best, p);
        }
        return best;
    }
    size_t highest(size_t p) const {
        size_t i = 0;
        for (auto m = domains[p] >> 1; m > 1; m >>= 1)
            ++i;
        return i;
    }
};
} // namespace mini_uv
