#pragma once
#include "catalog.hpp"

namespace mini_sql {
inline bool digit(char c) { return c >= '0' && c <= '9'; }
inline bool alpha(char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}

struct Lexer {
    Text sql, token;
    size_t pos = 0;
    bool valid = true;

    void step() {
        while (pos < sql.size() && (sql[pos] == ' ' || sql[pos] == '\t' ||
               sql[pos] == '\r' || sql[pos] == '\n')) ++pos;
        if (pos == sql.size()) {
            token = {};
            return;
        }
        size_t start = pos;
        char c = sql[pos++];
        if (alpha(c)) {
            while (pos < sql.size() && (alpha(sql[pos]) || digit(sql[pos]))) ++pos;
        } else if (digit(c)) {
            while (pos < sql.size() && digit(sql[pos])) ++pos;
        } else if (c == '\'') {
            while (pos < sql.size() && sql[pos] != '\'') ++pos;
            if (pos == sql.size()) valid = false;
            else ++pos;
        } else if ((c == '<' || c == '>') && pos < sql.size() && sql[pos] == '=') {
            ++pos;
        }
        token = sql.substr(start, pos - start);
    }

    bool eat(Text s) {
        if (!same(token, s)) return false;
        step();
        return true;
    }

    Text name() {
        auto s = token;
        if (s.empty() || !alpha(s.front())) return {};
        step();
        return s;
    }

    bool number(Id &n) {
        if (token.empty() || !digit(token.front())) return false;
        uint64_t x = 0;
        for (auto c : token) {
            x = x * 10 + c - '0';
            if (x > 0xffffffff) return false;
        }
        n = Id(x);
        step();
        return true;
    }
};

enum class Op { column, literal, add, sub, mul, quot };
enum class Agg { key, sum, avg, count };
enum class Test { eq, lt, le, gt, ge, contains };
struct Node {
    Op op;
    Text name{};
    Id value = 0;
};
struct Field {
    Text alias;
    Agg agg = Agg::key;
    std::vector<Node> expr;
    bool text = false;
};
struct Link {
    Text name;
    Id keys = 0;
    Text left[2], right[2];
};
struct Predicate {
    Text name, literal;
    Test op;
    Id number = 0;
};
struct SortKey {
    Text alias;
    bool desc;
};

struct Parser {
    Lexer lex;
    std::vector<Field> fields;
    Text from;
    std::vector<Link> joins;
    std::vector<Predicate> filters;
    std::vector<Text> groups;
    std::vector<SortKey> order;
    Id limit = 1000000;

    // Recursive descent with precedence climbing. Postfix order makes
    // compiled expressions directly executable as a stack of column vectors.
    bool expression(std::vector<Node> &code, Id min_precedence, Id depth) {
        if (depth >= 16 || code.size() >= 64) return false;
        if (lex.eat("(")) {
            if (!expression(code, 0, depth + 1) || !lex.eat(")")) return false;
        } else {
            Id n;
            if (lex.number(n)) code.push_back({Op::literal, {}, n});
            else {
                auto col = lex.name();
                if (col.empty()) return false;
                code.push_back({Op::column, col});
            }
        }
        for (;;) {
            Text t = lex.token;
            Id prec = (t == "+" || t == "-") ? 1 : (t == "*" || t == "/") ? 2 : 0;
            if (prec <= min_precedence) break;
            lex.step();
            if (!expression(code, prec, depth + 1)) return false;
            code.push_back({t == "+" ? Op::add : t == "-" ? Op::sub : t == "*" ? Op::mul : Op::quot});
        }
        return code.size() <= 64;
    }

    bool field() {
        if (fields.size() >= max_fields) return false;
        Field f;
        if (lex.eat("sum")) f.agg = Agg::sum;
        else if (lex.eat("avg")) f.agg = Agg::avg;
        else if (lex.eat("count")) f.agg = Agg::count;
        if (f.agg != Agg::key && !lex.eat("(")) return false;
        if (f.agg == Agg::count) {
            if (!lex.eat("*")) return false;
        } else if (!expression(f.expr, 0, 0)) return false;
        if (f.agg != Agg::key && !lex.eat(")")) return false;
        if (lex.eat("as")) f.alias = lex.name();
        else if (f.agg == Agg::key && f.expr.size() == 1) f.alias = f.expr[0].name;
        if (f.alias.empty()) return false;
        for (auto &prev : fields) if (same(f.alias, prev.alias)) return false;
        fields.push_back(std::move(f));
        return true;
    }

    bool parse() {
        lex.step();
        if (!lex.eat("select")) return false;
        do {
            if (!field()) return false;
        } while (lex.eat(","));
        if (!lex.eat("from")) return false;
        from = lex.name();
        if (from.empty()) return false;
        while (lex.eat("join")) {
            Link link;
            link.name = lex.name();
            if (link.name.empty() || !lex.eat("on")) return false;
            do {
                Id k = link.keys++;
                if (k == 2) return false;
                link.left[k] = lex.name();
                if (!lex.eat("=")) return false;
                link.right[k] = lex.name();
                if (link.left[k].empty() || link.right[k].empty()) return false;
            } while (lex.eat("and"));
            joins.push_back(link);
        }
        if (lex.eat("where")) {
            do {
                Predicate p;
                p.name = lex.name();
                if (p.name.empty()) return false;
                if (lex.eat("=")) p.op = Test::eq;
                else if (lex.eat("<")) p.op = Test::lt;
                else if (lex.eat("<=")) p.op = Test::le;
                else if (lex.eat(">")) p.op = Test::gt;
                else if (lex.eat(">=")) p.op = Test::ge;
                else if (lex.eat("like")) p.op = Test::contains;
                else return false;
                auto tok = lex.token;
                if (tok.size() >= 2 && tok.front() == '\'') {
                    p.literal = tok;
                    lex.step();
                } else if (!lex.number(p.number)) return false;
                filters.push_back(p);
            } while (lex.eat("and"));
        }
        if (lex.eat("group")) {
            if (!lex.eat("by")) return false;
            do { groups.push_back(lex.name()); } while (lex.eat(","));
        }
        if (lex.eat("order")) {
            if (!lex.eat("by")) return false;
            do {
                auto name = lex.name();
                bool desc = lex.eat("desc");
                if (!desc) lex.eat("asc");
                order.push_back({name, desc});
            } while (lex.eat(","));
        }
        if (lex.eat("limit") && !lex.number(limit)) return false;
        lex.eat(";");
        return lex.valid && lex.token.empty();
    }
};
} // namespace mini_sql
