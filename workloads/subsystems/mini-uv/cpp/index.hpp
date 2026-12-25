#pragma once
#include "semver.hpp"
#include <limits>
#include <vector>

namespace mini_uv {
using std::vector;

struct Span {
    uint32_t start = 0, end = 0;
    string_view get(string_view src) const { return src.substr(start, end - start); }
};
struct Edge {
    Span name, req;
    uint32_t pkg = 0;
    uint64_t allowed = 0;
};
struct Release {
    Span text;
    Version version;
    Span edges;
};
struct Package {
    Span name, releases;
    // Bit zero represents absence, not a release.
    uint64_t universe = 0;
};
struct Project {
    Span name, version, edges;
};
struct Index {
    vector<Package> packages;
    vector<Release> releases;
    vector<Edge> edges;
    vector<Project> projects;

    bool link_span(string_view input, Span deps) {
        uint32_t low_bound = 0;
        uint32_t npkgs = uint32_t(packages.size());
        for (uint32_t idx = deps.start; idx < deps.end; ++idx) {
            auto &edge = edges[idx];
            auto target = edge.name.get(input);
            uint32_t low = low_bound, high = npkgs;
            while (low < high) {
                uint32_t mid = low + (high - low) / 2;
                if (packages[mid].name.get(input) < target)
                    low = mid + 1;
                else
                    high = mid;
            }
            if (low == npkgs || packages[low].name.get(input) != target)
                return false;
            edge.pkg = low;
            low_bound = low + 1;
            const auto &pkg = packages[low];
            auto req = edge.req.get(input);
            if (req == "*") {
                edge.allowed = pkg.universe ^ 1;
                continue;
            }
            Interval interval;
            if (!interval.parse(req))
                return false;
            uint64_t mask = 0;
            auto span = pkg.releases;
            for (uint32_t i = span.start; i < span.end; ++i) {
                auto v = releases[i].version;
                if (!(v < interval.hi))
                    break;
                if (!(v < interval.lo))
                    mask |= uint64_t{2} << (i - span.start);
            }
            edge.allowed = mask;
        }
        return true;
    }

    // Resolve names in the sorted table, including forward references.
    bool link(string_view input) {
        for (const auto &r : releases) {
            if (!link_span(input, r.edges))
                return false;
        }
        for (const auto &p : projects) {
            if (!link_span(input, p.edges))
                return false;
        }
        return true;
    }
};

class Reader {
    string_view input;
    size_t pos = 0;
    bool eat(char want) {
        if (pos >= input.size() || input[pos] != want)
            return false;
        ++pos;
        return true;
    }
    template <bool Name>
    bool token(Span &s) {
        size_t p = pos;
        size_t n = input.size();
        if (p >= n || input[p] != '"')
            return false;
        ++p;
        size_t start = p;
        while (p < n && input[p] != '"') {
            auto c = input[p];
            if constexpr (Name) {
                if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') ||
                      (c >= 'A' && c <= 'Z') || c == '-' || c == '_'))
                    return false;
            } else {
                if (c < 33 || c > 126 || c == '\\')
                    return false;
            }
            ++p;
        }
        if (p == start || p >= n)
            return false;
        s.start = uint32_t(start);
        s.end = uint32_t(p);
        pos = p + 1;
        return true;
    }
    bool dependencies(Index &db, Span &span, string_view owner) {
        span.start = uint32_t(db.edges.size());
        if (!eat('['))
            return false;
        while (!eat(']')) {
            bool more = db.edges.size() != span.start;
            if (more && !eat(','))
                return false;
            Edge edge;
            if (!eat('[') || !token<true>(edge.name))
                return false;
            auto target = edge.name.get(input);
            if (target == owner || (more && db.edges.back().name.get(input) >= target))
                return false;
            if (!eat(',') || !token<false>(edge.req) || !eat(']'))
                return false;
            db.edges.push_back(edge);
        }
        span.end = uint32_t(db.edges.size());
        return true;
    }
    bool package(Index &db) {
        Package p;
        if (!eat('[') || !token<true>(p.name) || !eat(',') || !eat('['))
            return false;
        auto owner = p.name.get(input);
        if (!db.packages.empty() && db.packages.back().name.get(input) >= owner)
            return false;
        p.releases.start = uint32_t(db.releases.size());
        while (!eat(']')) {
            auto n = db.releases.size() - p.releases.start;
            if (n >= 62 || (n != 0 && !eat(',')))
                return false;
            Release r;
            if (!eat('[') || !token<false>(r.text) || !r.version.release(r.text.get(input)))
                return false;
            if (n != 0 && db.releases.back().version >= r.version)
                return false;
            if (!eat(',') || !dependencies(db, r.edges, owner) || !eat(']'))
                return false;
            db.releases.push_back(r);
        }
        p.releases.end = uint32_t(db.releases.size());
        if (p.releases.end == p.releases.start || !eat(']'))
            return false;
        p.universe = (uint64_t{2} << (p.releases.end - p.releases.start)) - 1;
        db.packages.push_back(p);
        return true;
    }
    bool project(Index &db) {
        Project p;
        Version v;
        if (!eat('[') || !token<true>(p.name) || !eat(',') || !token<false>(p.version) ||
            !v.release(p.version.get(input)))
            return false;
        if (!eat(',') || !dependencies(db, p.edges, {}) || !eat(']'))
            return false;
        db.projects.push_back(p);
        return true;
    }

  public:
    explicit Reader(string_view bytes) : input(bytes) {}
    bool parse(Index &db) {
        if (input.size() > std::numeric_limits<uint32_t>::max())
            return false;
        if (!eat('[') || !eat('['))
            return false;
        const size_t budget = std::min<size_t>(input.size(), 24 << 20);
        db.packages.reserve(budget / 512);
        db.releases.reserve(budget / 96);
        db.edges.reserve(budget / 24);
        while (!eat(']')) {
            if (!db.packages.empty() && !eat(','))
                return false;
            if (!package(db))
                return false;
        }
        if (!eat(',') || !eat('['))
            return false;
        while (!eat(']')) {
            if (!db.projects.empty() && !eat(','))
                return false;
            if (!project(db))
                return false;
        }
        return eat(']') && pos == input.size() && !db.packages.empty() &&
               !db.projects.empty() && db.link(input);
    }
};
} // namespace mini_uv
