#pragma once
#include "trail.hpp"
namespace mini_uv {
struct Link {
    size_t clause, previous;
};
class Solver {
    const Index &db;
    vector<Span> clauses;
    vector<Term> terms;
    vector<Link> links;
    vector<size_t> heads, pending;

    void add(const Term *src, size_t n) {
        size_t id = clauses.size(), start = terms.size();
        for (size_t i = 0; i < n; ++i) {
            auto t = src[i];
            if (t.mask == db.packages[t.pkg].universe())
                continue;
            links.push_back({id, heads[t.pkg]});
            heads[t.pkg] = terms.size();
            terms.push_back(t);
        }
        clauses.push_back({start, terms.size()});
        pending.push_back(id);
    }

    // A package has an inverted list of incompatibilities to wake.
    void assign(size_t pkg, uint64_t mask, size_t cause) {
        trail.assign(pkg, mask, cause);
        for (size_t i = heads[pkg]; i != none; i = links[i].previous)
            pending.push_back(links[i].clause);
    }

    bool propagate(size_t clause) {
        auto span = clauses[clause];
        Term unit{none, 0};
        for (size_t i = span.start; i < span.end; ++i) {
            auto t = terms[i];
            auto m = trail.domains[t.pkg];
            if (!(m & t.mask))
                return true;
            if (m & ~t.mask) {
                if (unit.pkg != none)
                    return true;
                unit = t;
            }
        }
        if (unit.pkg == none)
            return false; // Every term is satisfied: forbidden.
        assign(unit.pkg, trail.domains[unit.pkg] & ~unit.mask, clause);
        return true;
    }

    // Two clauses forbid the union of their pivot domains when the other
    // terms hold together. A non-universal pivot must survive resolution.
    bool derive(vector<Term> &conflict, size_t pivot, size_t cause) const {
        auto span = clauses[cause];
        bool found = false;
        for (size_t i = span.start; i < span.end; ++i) {
            auto t = terms[i];
            if (t.pkg == pivot)
                found = true;
            auto j = std::find_if(conflict.begin(), conflict.end(),
                                  [t](Term old) { return old.pkg == t.pkg; });
            if (j == conflict.end())
                conflict.push_back(t);
            else if (t.pkg == pivot)
                j->mask |= t.mask;
            else
                j->mask &= t.mask;
        }
        std::erase_if(conflict,
                      [&](Term t) { return t.mask == db.packages[t.pkg].universe(); });
        return found;
    }

    bool resolve_conflict(size_t clause, bool &possible) {
        auto span = clauses[clause];
        vector<Term> conflict(terms.begin() + span.start, terms.begin() + span.end);
        bool derived = false;
        while (!conflict.empty()) {
            size_t pivot = none, latest = 0, previous = 0;
            for (auto t : conflict) {
                auto idx = trail.satisfier(t);
                if (idx == none)
                    return false;
                if (pivot == none || idx > latest) {
                    if (pivot != none)
                        previous = std::max(previous, trail.history[latest].level);
                    latest = idx;
                    pivot = t.pkg;
                } else
                    previous = std::max(previous, trail.history[idx].level);
            }
            auto last = trail.history[latest];
            if (previous < last.level) {
                trail.backtrack(previous);
                pending.clear();
                pending.reserve(clauses.size());
                for (size_t id = 0; id < clauses.size(); ++id)
                    pending.push_back(id);
                if (derived)
                    add(conflict.data(), conflict.size());
                return true;
            }
            if (last.cause == none || !derive(conflict, pivot, last.cause))
                return false;
            derived = true;
        }
        possible = false;
        return true;
    }

    void decide(size_t p) {
        auto version = trail.highest(p);
        auto bit = uint64_t{2} << version;
        if (trail.domains[p] != bit) {
            ++trail.level;
            assign(p, bit, none);
        }
        if (trail.expanded[p] & bit)
            return;
        trail.expanded[p] |= bit;
        auto idx = db.packages[p].releases.start + version;
        auto deps = db.releases[idx].edges;
        for (size_t i = deps.start; i < deps.end; ++i) {
            auto e = db.edges[i];
            Term pair[] = {{p, bit}, {e.pkg, db.packages[e.pkg].universe() ^ e.allowed}};
            add(pair, 2);
        }
    }

  public:
    Trail trail;
    explicit Solver(const Index &index)
        : db(index), heads(index.packages.size(), none), trail(index) {}
    bool solve(const Project &project, bool &possible) {
        possible = true;
        for (size_t i = project.edges.start; i < project.edges.end; ++i) {
            auto e = db.edges[i];
            Term root{e.pkg, db.packages[e.pkg].universe() ^ e.allowed};
            add(&root, 1);
        }
        for (;;) {
            while (!pending.empty()) {
                size_t id = pending.back();
                pending.pop_back();
                if (!propagate(id) && !resolve_conflict(id, possible))
                    return false;
                if (!possible)
                    return true;
            }
            auto p = trail.choose();
            if (p == none)
                return true;
            decide(p);
        }
    }
};
} // namespace mini_uv
