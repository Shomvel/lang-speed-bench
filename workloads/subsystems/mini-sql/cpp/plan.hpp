#pragma once
#include "syntax.hpp"

namespace mini_sql {
struct Filter {
    Id column;
    Test op;
    Id value;
    Text part;
};

struct Scan {
    Id table, first = 0, after;
    int index = -1;
    std::vector<Filter> filters;
};

struct Join {
    Id table, keys;
    Id build[2]{}, probe[2]{};
    std::vector<Id> slots;
};

struct Order {
    Id field;
    bool desc;
};

struct Plan {
    const Catalog &db;
    Parser &q;
    Id base = 0;
    std::array<bool, max_tables> used{};
    std::array<Scan, max_tables> scans{};
    std::vector<Join> joins;
    std::vector<Id> keys;
    std::vector<Order> order;

    template <typename T>
    static bool find(const std::vector<T> &xs, Text name, Id &i) {
        for (i = 0; i < xs.size(); ++i)
            if (same(xs[i].name, name)) return true;
        return false;
    }

    bool alias(Text name, Id &i) const {
        for (i = 0; i < q.fields.size(); ++i)
            if (same(q.fields[i].alias, name)) return true;
        return false;
    }

    bool bind_join(const Link &link) {
        Join j;
        if (!find(db.tables, link.name, j.table) || used[j.table]) return false;
        j.keys = link.keys;
        for (Id k = 0; k < link.keys; ++k) {
            Id a, b;
            if (!find(db.columns, link.left[k], a) || !find(db.columns, link.right[k], b))
                return false;
            if (db.columns[b].table == j.table) std::swap(a, b);
            if (db.columns[a].table != j.table || !used[db.columns[b].table] ||
                (db.columns[a].kind == 1) != (db.columns[b].kind == 1)) return false;
            j.build[k] = a;
            j.probe[k] = b;
        }
        used[j.table] = true;
        joins.push_back(std::move(j));
        return true;
    }

    bool bind_filter(const Predicate &p) {
        Id id;
        if (!find(db.columns, p.name, id)) return false;
        auto &c = db.columns[id];
        if (!used[c.table] || (c.kind == 1) != !p.literal.empty()) return false;
        Scan &s = scans[c.table];
        Cell value = p.number;
        if (c.kind == 1) {
            Text text = p.literal.substr(1, p.literal.size() - 2);
            if (p.op == Test::contains) {
                if (text.size() < 2 || text.front() != '%' || text.back() != '%') return false;
                auto needle = text.substr(1, text.size() - 2);
                if (needle.find_first_of("%_") != Text::npos) return false;
                s.filters.push_back({id, p.op, 0, needle});
                return true;
            }
            if (p.op != Test::eq) return false;
            auto it = std::lower_bound(db.dict.begin(), db.dict.end(), text);
            value = (it != db.dict.end() && *it == text) ? Cell(it - db.dict.begin())
                                                          : Cell(db.dict.size());
        } else if (p.op == Test::contains) return false;
        if (c.kind == 2 && (s.index < 0 || s.index == int(id))) {
            s.index = int(id);
            std::span<const Id> values{c.cells.get(), db.tables[c.table].count};
            if (p.op == Test::eq || p.op == Test::gt || p.op == Test::ge)
                s.first = std::max(s.first, c.index.seek(values, value + (p.op == Test::gt)));
            if (p.op == Test::eq || p.op == Test::lt || p.op == Test::le)
                s.after = std::min(s.after, c.index.seek(values, value + (p.op != Test::lt)));
        } else {
            s.filters.push_back({id, p.op, Id(value), {}});
        }
        return true;
    }

    // Bound the magnitude of each vector result up front. A many-to-one
    // probe never emits more rows than the base relation.
    bool bind_field(Field &f) {
        if (f.agg == Agg::count) return true;
        std::array<Cell, max_fields> bounds{};
        Id top = 0;
        for (Node &op : f.expr) {
            if (op.op == Op::column || op.op == Op::literal) {
                if (top == max_fields) return false;
                if (op.op == Op::literal) bounds[top++] = op.value;
                else {
                    if (!find(db.columns, op.name, op.value)) return false;
                    const auto &c = db.columns[op.value];
                    if (!used[c.table]) return false;
                    if (c.kind == 1) {
                        if (f.agg != Agg::key || f.expr.size() != 1) return false;
                        f.text = true;
                    }
                    bounds[top++] = c.high;
                }
            } else {
                if (top < 2) return false;
                Cell right = bounds[--top];
                Cell &left = bounds[top - 1];
                if (op.op == Op::mul) {
                    if (right && left > max_cell / right) return false;
                    left *= right;
                } else if (op.op != Op::quot) {
                    if (left > max_cell - right) return false;
                    left += right;
                }
            }
        }
        return top == 1 && (f.agg == Agg::key || bounds[0] <= max_cell / db.tables[base].count);
    }

    bool bind() {
        if (!find(db.tables, q.from, base)) return false;
        used[base] = true;
        for (Id i = 0; i < db.tables.size(); ++i) {
            scans[i].table = i;
            scans[i].after = db.tables[i].count;
        }
        for (auto &link : q.joins) if (!bind_join(link)) return false;
        for (auto &p : q.filters) if (!bind_filter(p)) return false;
        for (auto &f : q.fields) if (!bind_field(f)) return false;
        std::array<bool, max_fields> grouped{};
        for (auto name : q.groups) {
            Id i;
            if (!alias(name, i) || grouped[i] || q.fields[i].agg != Agg::key) return false;
            grouped[i] = true;
            keys.push_back(i);
        }
        for (Id i = 0; i < q.fields.size(); ++i)
            if (grouped[i] != (q.fields[i].agg == Agg::key)) return false;
        for (auto term : q.order) {
            Id i;
            if (!alias(term.alias, i) || q.fields[i].agg == Agg::avg) return false;
            order.push_back({i, term.desc});
        }
        return true;
    }
};
} // namespace mini_sql
