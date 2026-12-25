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

inline void sql_scan(const Catalog &db, const Scan &s, Id start, Batch &b) {
    Id n = std::min(width, s.after - start);
    b.n = n;
    auto &rows = b.rows[s.table];
    for (Id i = 0; i < n; ++i) b.active[i] = i;
    if (s.index < 0) {
        for (Id i = 0; i < n; ++i) rows[i] = start + i;
    } else {
        const auto &idx_rows = db.columns[s.index].index.rows;
        std::copy_n(idx_rows.begin() + start, n, rows);
    }
    for (const auto &f : s.filters) {
        if (b.n == 0) break;
        const auto &cells = db.columns[f.column].cells;
        Id keep = 0;
        Id val = f.value;
        switch (f.op) {
        case Test::lt:
            for (Id i = 0; i < b.n; ++i) {
                Id lane = b.active[i];
                if (cells[rows[lane]] < val) b.active[keep++] = lane;
            }
            break;
        case Test::le:
            for (Id i = 0; i < b.n; ++i) {
                Id lane = b.active[i];
                if (cells[rows[lane]] <= val) b.active[keep++] = lane;
            }
            break;
        case Test::gt:
            for (Id i = 0; i < b.n; ++i) {
                Id lane = b.active[i];
                if (cells[rows[lane]] > val) b.active[keep++] = lane;
            }
            break;
        case Test::ge:
            for (Id i = 0; i < b.n; ++i) {
                Id lane = b.active[i];
                if (cells[rows[lane]] >= val) b.active[keep++] = lane;
            }
            break;
        case Test::eq:
            for (Id i = 0; i < b.n; ++i) {
                Id lane = b.active[i];
                if (cells[rows[lane]] == val) b.active[keep++] = lane;
            }
            break;
        case Test::contains: {
            const auto &dict = db.dict;
            Text part = f.part;
            for (Id i = 0; i < b.n; ++i) {
                Id lane = b.active[i];
                if (dict[cells[rows[lane]]].find(part) != Text::npos) b.active[keep++] = lane;
            }
            break;
        }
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

inline bool sql_build(const Catalog &db, const Scan &s, Join &j, Batch &b) {
    Id capacity = 2;
    while (capacity < 2 * db.tables[s.table].count) capacity *= 2;
    j.slots.assign(capacity, 0);
    auto &slots = j.slots;
    Id mask = capacity - 1;
    const auto &b0 = db.columns[j.build[0]].cells;
    if (j.keys == 1) {
        for (Id start = s.first; start < s.after; start += width) {
            sql_scan(db, s, start, b);
            const auto &trows = b.rows[s.table];
            for (Id i = 0; i < b.n; ++i) {
                Id row = trows[b.active[i]];
                Id a = b0[row];
                Id pos = bucket(a, mask);
                while (slots[pos] != 0) {
                    if (b0[slots[pos] - 1] == a) return false;
                    pos = (pos + 1) & mask;
                }
                slots[pos] = row + 1;
            }
        }
    } else {
        const auto &b1 = db.columns[j.build[1]].cells;
        for (Id start = s.first; start < s.after; start += width) {
            sql_scan(db, s, start, b);
            const auto &trows = b.rows[s.table];
            for (Id i = 0; i < b.n; ++i) {
                Id row = trows[b.active[i]];
                Id a = b0[row];
                Id z = b1[row];
                Id pos = bucket(hash_next(a, z), mask);
                while (slots[pos] != 0) {
                    Id prev = slots[pos] - 1;
                    if (b0[prev] == a && b1[prev] == z) return false;
                    pos = (pos + 1) & mask;
                }
                slots[pos] = row + 1;
            }
        }
    }
    return true;
}

inline void sql_probe(const Catalog &db, const Join &j, Batch &b) {
    const auto &slots = j.slots;
    if (slots.empty()) {
        b.n = 0;
        return;
    }
    Id mask = Id(slots.size() - 1);
    Id keep = 0;
    const auto &left = db.columns[j.probe[0]];
    const auto &p0 = left.cells;
    const auto &p0_rows = b.rows[left.table];
    const auto &b0 = db.columns[j.build[0]].cells;
    auto &dst_rows = b.rows[j.table];
    if (j.keys == 1) {
        for (Id i = 0; i < b.n; ++i) {
            Id lane = b.active[i];
            Id a = p0[p0_rows[lane]];
            Id pos = bucket(a, mask);
            Id found = 0;
            while (slots[pos] != 0) {
                Id slot = slots[pos];
                if (b0[slot - 1] == a) {
                    found = slot;
                    break;
                }
                pos = (pos + 1) & mask;
            }
            if (found) {
                dst_rows[lane] = found - 1;
                b.active[keep++] = lane;
            }
        }
    } else {
        const auto &right = db.columns[j.probe[1]];
        const auto &p1 = right.cells;
        const auto &p1_rows = b.rows[right.table];
        const auto &b1 = db.columns[j.build[1]].cells;
        for (Id i = 0; i < b.n; ++i) {
            Id lane = b.active[i];
            Id a = p0[p0_rows[lane]];
            Id z = p1[p1_rows[lane]];
            Id pos = bucket(hash_next(a, z), mask);
            Id found = 0;
            while (slots[pos] != 0) {
                Id slot = slots[pos];
                Id row = slot - 1;
                if (b0[row] == a && b1[row] == z) {
                    found = slot;
                    break;
                }
                pos = (pos + 1) & mask;
            }
            if (found) {
                dst_rows[lane] = found - 1;
                b.active[keep++] = lane;
            }
        }
    }
    b.n = keep;
}

inline bool sql_evaluate(const Catalog &db, const Field &f, Id index, Batch &b) {
    if (f.agg == Agg::count) return true;
    Id n = b.n;
    auto &out = b.results[index];
    if (f.expr.size() == 1) {
        const auto &op = f.expr[0];
        if (op.op == Op::column) {
            const auto &c = db.columns[op.value];
            const auto &cells = c.cells;
            const auto &trows = b.rows[c.table];
            for (Id i = 0; i < n; ++i) out[i] = cells[trows[b.active[i]]];
            return true;
        }
        if (op.op == Op::literal) {
            std::fill_n(out, n, op.value);
            return true;
        }
        return false;
    }
    Id top = 0;
    size_t last = f.expr.size() - 1;
    for (size_t step = 0; step < last; ++step) {
        const auto &op = f.expr[step];
        if (op.op == Op::column) {
            const auto &c = db.columns[op.value];
            const auto &cells = c.cells;
            const auto &trows = b.rows[c.table];
            auto &result = b.stack[top++];
            for (Id i = 0; i < n; ++i) result[i] = cells[trows[b.active[i]]];
        } else if (op.op == Op::literal) {
            std::fill_n(b.stack[top++], n, op.value);
        } else {
            const auto &right = b.stack[--top];
            auto &left = b.stack[top - 1];
            switch (op.op) {
            case Op::add:
                for (Id i = 0; i < n; ++i) left[i] += right[i];
                break;
            case Op::sub:
                for (Id i = 0; i < n; ++i) left[i] -= right[i];
                break;
            case Op::mul:
                for (Id i = 0; i < n; ++i) left[i] *= right[i];
                break;
            case Op::quot:
                for (Id i = 0; i < n; ++i) {
                    if (right[i] == 0) return false;
                    left[i] /= right[i];
                }
                break;
            default: return false;
            }
        }
    }
    if (top != 2) return false;
    const auto &left = b.stack[0];
    const auto &right = b.stack[1];
    switch (f.expr[last].op) {
    case Op::add:
        for (Id i = 0; i < n; ++i) out[i] = left[i] + right[i];
        break;
    case Op::sub:
        for (Id i = 0; i < n; ++i) out[i] = left[i] - right[i];
        break;
    case Op::mul:
        for (Id i = 0; i < n; ++i) out[i] = left[i] * right[i];
        break;
    case Op::quot:
        for (Id i = 0; i < n; ++i) {
            if (right[i] == 0) return false;
            out[i] = left[i] / right[i];
        }
        break;
    default: return false;
    }
    return true;
}
} // namespace mini_sql
