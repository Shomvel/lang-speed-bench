#pragma once
#include "trail.hpp"
namespace mini_uv {
class Ready {
    vector<uint32_t> heap;

  public:
    void push(uint32_t p) {
        size_t i = heap.size();
        heap.push_back(p);
        while (i) {
            size_t parent = (i - 1) / 2;
            if (heap[parent] <= p)
                break;
            heap[i] = heap[parent];
            i = parent;
        }
        heap[i] = p;
    }
    uint32_t pop() {
        if (heap.empty())
            return none;
        uint32_t result = heap.front(), last = heap.back();
        size_t i = 0;
        heap.pop_back();
        if (!heap.empty()) {
            while (i * 2 + 1 < heap.size()) {
                size_t child = i * 2 + 1;
                if (child + 1 < heap.size() && heap[child + 1] < heap[child])
                    ++child;
                if (last <= heap[child])
                    break;
                heap[i] = heap[child];
                i = child;
            }
            heap[i] = last;
        }
        return result;
    }
};

struct Dependent {
    uint32_t pkg, next;
};
struct Plan {
    vector<uint32_t> selected, order;

    // Traverse only reachable versions; a rolled-back candidate is not a
    // package. Store reverse edges for Kahn ordering with name tie breaking.
    bool build(const Index &db, const Trail &trail, Span roots) {
        auto n = db.packages.size();
        selected.assign(n, none);
        vector<uint32_t> head(n, none), waiting(n), visit;
        vector<Dependent> links;
        Ready ready;
        size_t count = 0;
        for (uint32_t i = roots.start; i < roots.end; ++i) {
            auto edge = db.edges[i];
            if (!(edge.allowed & trail.domains[edge.pkg]))
                return false;
            visit.push_back(edge.pkg);
        }
        while (!visit.empty()) {
            auto p = visit.back();
            visit.pop_back();
            if (selected[p] != none)
                continue;
            auto m = trail.domains[p];
            if ((m & 1) || m == 0 || (m & (m - 1)))
                return false;
            selected[p] = db.packages[p].releases.start + trail.highest(p);
            ++count;
            auto deps = db.releases[selected[p]].edges;
            for (uint32_t i = deps.start; i < deps.end; ++i) {
                auto edge = db.edges[i];
                auto q = edge.pkg;
                if (!(edge.allowed & trail.domains[q]))
                    return false;
                links.push_back({p, head[q]});
                head[q] = uint32_t(links.size() - 1);
                ++waiting[p];
                visit.push_back(q);
            }
            if (waiting[p] == 0)
                ready.push(p);
        }
        order.reserve(count);
        for (auto p = ready.pop(); p != none; p = ready.pop()) {
            order.push_back(p);
            for (auto i = head[p]; i != none; i = links[i].next) {
                auto q = links[i].pkg;
                if (--waiting[q] == 0)
                    ready.push(q);
            }
        }
        return count == order.size();
    }
};
} // namespace mini_uv
