#pragma once
#include "plan.hpp"

namespace mini_sql {
// Row IDs remain stationary throughout a batch. The active lane list shrinks
// as filters and joins reject rows; no joined tuples are copied.
struct Batch {
    Id n;
    Id active[width];
    Id rows[max_tables][width];
    Cell stack[max_fields][width];
    Cell results[max_fields][width];
};

inline bool matches(const Filter &f, Id x, const Catalog &db) {
    switch (f.op) {
    case Test::lt: return x < f.value;
    case Test::le: return x <= f.value;
    case Test::gt: return x > f.value;
    case Test::ge: return x >= f.value;
    case Test::eq: return x == f.value;
    case Test::contains: return db.dict[x].find(f.part) != Text::npos;
    }
    return false;
}

inline void sql_scan(const Catalog &db, const Scan &s, Id start, Batch &b) {
    b.n = std::min(width, s.after - start);
    auto rows = b.rows[s.table];
    for (Id i = 0; i < b.n; ++i) {
        b.active[i] = i;
        rows[i] = s.index < 0 ? start + i : db.columns[s.index].index.rows[start + i];
    }
    for (auto &f : s.filters) {
        auto &col = db.columns[f.column];
        Id keep = 0;
        for (Id i = 0; i < b.n; ++i) {
            Id lane = b.active[i];
            if (matches(f, col.cells[rows[lane]], db)) b.active[keep++] = lane;
        }
        b.n = keep;
    }
}

inline Id hash_next(Id h, Cell x) {
    return (h * 65599u) ^ Id(x);
}

inline Id bucket(Id hash, Id mask) {
    Id h = hash * 2654435761u;
    return (h ^ (h >> 16)) & mask;
}

inline Id locate(const Catalog &db, const Join &j, Id a, Id b) {
    Id h = j.keys == 1 ? a : hash_next(a, b);
    Id mask = j.slots.size() - 1;
    Id pos = bucket(h, mask);
    while (j.slots[pos] != 0) {
        Id row = j.slots[pos] - 1;
        if (a == db.columns[j.build[0]].cells[row] &&
            (j.keys == 1 || b == db.columns[j.build[1]].cells[row])) break;
        pos = (pos + 1) & mask;
    }
    return pos;
}

inline bool sql_build(const Catalog &db, const Scan &s, Join &j, Batch &b) {
    Id capacity = 2;
    while (capacity < 2 * db.tables[s.table].count) capacity *= 2;
    j.slots.resize(capacity);
    for (Id start = s.first; start < s.after; start += width) {
        sql_scan(db, s, start, b);
        for (Id i = 0; i < b.n; ++i) {
            Id row = b.rows[s.table][b.active[i]];
            Id a = db.columns[j.build[0]].cells[row];
            Id z = j.keys == 1 ? 0 : db.columns[j.build[1]].cells[row];
            Id pos = locate(db, j, a, z);
            if (j.slots[pos] != 0) return false; // unique dimension key required
            j.slots[pos] = row + 1;
        }
    }
    return true;
}

inline void sql_probe(const Catalog &db, const Join &j, Batch &b) {
    Id keep = 0;
    auto &left = db.columns[j.probe[0]];
    auto &right = db.columns[j.probe[1]];
    for (Id i = 0; i < b.n; ++i) {
        Id lane = b.active[i];
        Id a = left.cells[b.rows[left.table][lane]];
        Id z = j.keys == 1 ? 0 : right.cells[b.rows[right.table][lane]];
        Id found = j.slots[locate(db, j, a, z)];
        if (found) {
            b.rows[j.table][lane] = found - 1;
            b.active[keep++] = lane;
        }
    }
    b.n = keep;
}

inline bool sql_evaluate(const Catalog &db, const Field &f, Id index, Batch &b) {
    Id top = 0;
    for (auto &op : f.expr) {
        if (op.op == Op::column) {
            auto &c = db.columns[op.value];
            auto result = b.stack[top++];
            for (Id i = 0; i < b.n; ++i)
                result[i] = c.cells[b.rows[c.table][b.active[i]]];
        } else if (op.op == Op::literal) {
            std::fill_n(b.stack[top++], b.n, op.value);
        } else {
            auto right = b.stack[--top];
            auto left = b.stack[top - 1];
            switch (op.op) {
            case Op::add:
                for (Id i = 0; i < b.n; ++i) left[i] += right[i];
                break;
            case Op::sub:
                for (Id i = 0; i < b.n; ++i) left[i] -= right[i];
                break;
            case Op::mul:
                for (Id i = 0; i < b.n; ++i) left[i] *= right[i];
                break;
            case Op::quot:
                for (Id i = 0; i < b.n; ++i) {
                    if (right[i] == 0) return false;
                    left[i] /= right[i];
                }
                break;
            default: return false;
            }
        }
    }
    if (f.agg != Agg::count) std::copy_n(b.stack[0], b.n, b.results[index]);
    return true;
}
} // namespace mini_sql
