#pragma once
#include "semver.hpp"
#include <vector>

namespace mini_uv {
using std::vector;

struct Span {
    size_t start, end;
    // Only token spans validated by Reader are used as string slices.
    string_view get(string_view src) const { return {src.data() + start, end - start}; }
};
struct Edge {
    Span name, req;
    size_t pkg = 0;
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
    uint64_t universe() const { return (uint64_t{2} << (releases.end - releases.start)) - 1; }
};
struct Project {
    Span name, version, edges;
};
struct Index {
    vector<Package> packages;
    vector<Release> releases;
    vector<Edge> edges;
    vector<Project> projects;

    // Resolve names in the sorted table, including forward references.
    bool link(string_view input) {
        for (auto &edge : edges) {
            auto target = edge.name.get(input);
            size_t low = 0, high = packages.size();
            while (low < high) {
                auto mid = (low + high) / 2;
                if (packages[mid].name.get(input) < target)
                    low = mid + 1;
                else
                    high = mid;
            }
            if (low == packages.size() || packages[low].name.get(input) != target)
                return false;
            edge.pkg = low;
            auto span = packages[low].releases;
            Interval interval;
            if (!interval.parse(edge.req.get(input)))
                return false;
            for (size_t i = span.start; i < span.end; ++i) {
                if (interval.contains(releases[i].version))
                    edge.allowed |= uint64_t{2} << (i - span.start);
            }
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
    bool token(Span &s, bool name = false) {
        if (!eat('"'))
            return false;
        s.start = pos;
        while (pos < input.size() && input[pos] != '"') {
            auto c = input[pos];
            if (name) {
                if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') ||
                      (c >= 'A' && c <= 'Z') || c == '-' || c == '_'))
                    return false;
            } else if (c < 33 || c > 126 || c == '\\')
                return false;
            ++pos;
        }
        s.end = pos;
        return s.start != s.end && eat('"');
    }
    bool dependencies(Index &db, Span &span, string_view owner) {
        span.start = db.edges.size();
        if (!eat('['))
            return false;
        while (!eat(']')) {
            bool more = db.edges.size() != span.start;
            if (more && !eat(','))
                return false;
            Edge edge;
            if (!eat('[') || !token(edge.name, true))
                return false;
            auto target = edge.name.get(input);
            if (target == owner || (more && db.edges.back().name.get(input) >= target))
                return false;
            if (!eat(',') || !token(edge.req) || !eat(']'))
                return false;
            db.edges.push_back(edge);
        }
        span.end = db.edges.size();
        return true;
    }
    bool package(Index &db) {
        Package p;
        if (!eat('[') || !token(p.name, true) || !eat(',') || !eat('['))
            return false;
        auto owner = p.name.get(input);
        if (!db.packages.empty() && db.packages.back().name.get(input) >= owner)
            return false;
        p.releases.start = db.releases.size();
        while (!eat(']')) {
            auto n = db.releases.size() - p.releases.start;
            if (n >= 62 || (n != 0 && !eat(',')))
                return false;
            Release r;
            if (!eat('[') || !token(r.text) || !r.version.release(r.text.get(input)))
                return false;
            if (n != 0 && db.releases.back().version >= r.version)
                return false;
            if (!eat(',') || !dependencies(db, r.edges, owner) || !eat(']'))
                return false;
            db.releases.push_back(r);
        }
        p.releases.end = db.releases.size();
        if (p.releases.end == p.releases.start || !eat(']'))
            return false;
        db.packages.push_back(p);
        return true;
    }
    bool project(Index &db) {
        Project p;
        Version v;
        if (!eat('[') || !token(p.name, true) || !eat(',') || !token(p.version) ||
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
