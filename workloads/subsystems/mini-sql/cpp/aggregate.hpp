#pragma once
#include "vectors.hpp"
#include <charconv>

namespace mini_sql {
struct Group {
    Id hash = 0;
    Id count = 0;
    Cell values[max_fields]{};
};

struct Groups {
    const Plan &plan;
    std::vector<Group> rows;
    std::vector<Id> slots;
    explicit Groups(const Plan &p) : plan(p), slots(16) {
        // Scalar aggregates return one row even on empty input.
        if (p.keys.empty()) {
            rows.emplace_back();
            slots[0] = 1;
        }
    }

    void grow() {
        slots.assign(slots.size() * 2, 0);
        Id mask = slots.size() - 1;
        for (Id i = 0; i < rows.size(); ++i) {
            Id pos = bucket(rows[i].hash, mask);
            while (slots[pos]) pos = (pos + 1) & mask;
            slots[pos] = i + 1;
        }
    }

    Group &lookup(const Batch &b, Id i) {
        if (rows.size() * 2 >= slots.size()) grow();
        Id hash = 0;
        for (Id k : plan.keys) hash = hash_next(hash, b.results[k][i]);
        Id mask = slots.size() - 1;
        Id pos = bucket(hash, mask);
        while (slots[pos]) {
            auto &g = rows[slots[pos] - 1];
            bool equal = true;
            for (Id k : plan.keys) {
                if (g.values[k] != b.results[k][i]) {
                    equal = false;
                    break;
                }
            }
            if (equal) return g;
            pos = (pos + 1) & mask;
        }
        auto &g = rows.emplace_back();
        g.hash = hash;
        for (Id k : plan.keys) g.values[k] = b.results[k][i];
        slots[pos] = rows.size();
        return g;
    }

    void sql_aggregate(const Batch &b) {
        for (Id i = 0; i < b.n; ++i) {
            auto &g = lookup(b, i);
            ++g.count;
            for (Id k = 0; k < plan.q.fields.size(); ++k) {
                auto kind = plan.q.fields[k].agg;
                if (kind == Agg::count) g.values[k] = g.count;
                else if (kind != Agg::key) g.values[k] += b.results[k][i];
            }
        }
    }

    bool before(Id a, Id b) const {
        for (auto key : plan.order) {
            auto x = rows[a].values[key.field];
            auto y = rows[b].values[key.field];
            if (x != y) return key.desc ? x > y : x < y;
        }
        return a < b;
    }

    void sift(std::vector<Id> &heap, Id size) const {
        Id i = 0;
        while (2 * i + 1 < size) {
            Id k = 2 * i + 1;
            if (k + 1 < size && before(heap[k], heap[k + 1])) ++k;
            if (!before(heap[i], heap[k])) break;
            std::swap(heap[i], heap[k]);
            i = k;
        }
    }

    // Keep the worst retained row at the root; drain the heap in-place.
    std::vector<Id> top_n() const {
        std::vector<Id> heap;
        if (plan.q.limit == 0) return heap;
        for (Id i = 0; i < rows.size(); ++i) {
            if (heap.size() < plan.q.limit) {
                Id j = heap.size();
                heap.push_back(i);
                while (j && before(heap[(j - 1) / 2], heap[j])) {
                    std::swap(heap[(j - 1) / 2], heap[j]);
                    j = (j - 1) / 2;
                }
            } else if (before(i, heap[0])) {
                heap[0] = i;
                sift(heap, heap.size());
            }
        }
        for (Id n = heap.size(); n > 1; --n) {
            std::swap(heap[0], heap[n - 1]);
            sift(heap, n - 1);
        }
        return heap;
    }

    bool render(std::vector<uint8_t> &out) const {
        auto number = [&](Cell n) {
            char buf[24];
            auto end = std::to_chars(buf, buf + sizeof(buf), n).ptr;
            out.insert(out.end(), buf, end);
        };
        for (auto id : top_n()) {
            const auto &g = rows[id];
            for (Id k = 0; k < plan.q.fields.size(); ++k) {
                if (k) out.push_back('|');
                auto &f = plan.q.fields[k];
                Cell x = g.values[k];
                if (g.count == 0 && f.agg != Agg::count) {
                    out.insert(out.end(), {'N','U','L','L'});
                } else if (f.text) {
                    auto s = plan.db.dict[x];
                    out.insert(out.end(), s.begin(), s.end());
                } else if (f.agg == Agg::avg) {
                    double scaled = double(x) / double(g.count) * 10000.0 + 0.5;
                    if (x < 0 || scaled >= double(max_cell)) return false;
                    Cell v = Cell(scaled);
                    number(v / 10000);
                    out.push_back('.');
                    for (int d = 1000; d; d /= 10) out.push_back('0' + (v / d) % 10);
                } else {
                    number(x);
                }
            }
            out.push_back('\n');
        }
        out.push_back('\n');
        return true;
    }
};

inline bool sql_execute(Plan &plan, std::vector<uint8_t> &out) {
    Batch b;
    for (auto &j : plan.joins)
        if (!sql_build(plan.db, plan.scans[j.table], j, b)) return false;
    Groups groups(plan);
    auto &scan = plan.scans[plan.base];
    for (Id i = scan.first; i < scan.after; i += width) {
        sql_scan(plan.db, scan, i, b);
        for (auto &j : plan.joins) sql_probe(plan.db, j, b);
        if (!b.n) continue;
        for (Id k = 0; k < plan.q.fields.size(); ++k)
            if (!sql_evaluate(plan.db, plan.q.fields[k], k, b)) return false;
        groups.sql_aggregate(b);
    }
    return groups.render(out);
}
} // namespace mini_sql
