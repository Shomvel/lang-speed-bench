#pragma once
#include "index.hpp"
#include <bit>
#include <limits>
namespace mini_uv {
constexpr uint32_t none = std::numeric_limits<uint32_t>::max();
struct Term {
    uint32_t pkg;
    uint64_t mask;
};
struct Change {
    uint32_t pkg, previous, cause, level;
    uint64_t before;
};
struct Trail {
    vector<uint64_t> domains, expanded;
    vector<uint32_t> touched;
    vector<uint8_t> seen;
    vector<uint32_t> heads;
    vector<Change> history;
    uint32_t level = 0;

    explicit Trail(const Index &db)
        : domains(db.packages.size()), expanded(db.packages.size()),
          seen(db.packages.size()), heads(db.packages.size(), none) {
        for (size_t i = 0; i < db.packages.size(); ++i)
            domains[i] = db.packages[i].universe;
    }
    void assign(uint32_t p, uint64_t mask, uint32_t cause) {
        if (!seen[p]) {
            touched.push_back(p);
            seen[p] = 1;
        }
        history.push_back({p, heads[p], cause, level, domains[p]});
        heads[p] = uint32_t(history.size() - 1);
        domains[p] = mask;
    }
    void backtrack(uint32_t target) {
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
    uint32_t satisfier(Term t) const {
        for (auto i = heads[t.pkg]; i != none; i = history[i].previous)
            if (history[i].before & ~t.mask)
                return i;
        return none;
    }
    uint32_t choose() const {
        uint32_t best = none;
        for (auto p : touched) {
            if (p >= best)
                continue;
            auto m = domains[p];
            if ((m & 1) || (!(m & (m - 1)) && (expanded[p] & m)))
                continue;
            best = p;
        }
        return best;
    }
    uint32_t highest(uint32_t p) const {
        return uint32_t(std::bit_width(domains[p]) - 2);
    }
};
} // namespace mini_uv
