const std = @import("std");
const cat = @import("catalog.zig");
const A = cat.A;
const Text = cat.Text;
const List = cat.List;
const bad = cat.bad;

fn alpha(c: u8) bool {
    return std.ascii.isAlphabetic(c) or c == '_';
}

pub const Op = enum { column, literal, add, sub, mul, quot };
pub const Agg = enum { key, sum, avg, count };
pub const Test = enum { eq, lt, le, gt, ge, contains };
pub const Node = struct { op: Op, name: Text = "", value: usize = 0 };
pub const Field = struct {
    alias: Text = "",
    agg: Agg = .key,
    expr: List(Node) = .{},
    text: bool = false,
};
const Link = struct { name: Text, keys: usize = 0, left: [2]Text = undefined, right: [2]Text = undefined };
const Predicate = struct { name: Text, op: Test, literal: ?Text = null, number: u32 = 0 };
const Order = struct { alias: Text, desc: bool };

const Lexer = struct {
    sql: Text,
    token: Text = "",
    pos: usize = 0,
    valid: bool = true,

    fn step(l: *Lexer) void {
        const s = l.sql;
        while (l.pos < s.len and std.ascii.isWhitespace(s[l.pos])) l.pos += 1;
        if (l.pos == s.len) {
            l.token = "";
            return;
        }
        const start = l.pos;
        const c = s[l.pos];
        l.pos += 1;
        if (alpha(c)) {
            while (l.pos < s.len and (alpha(s[l.pos]) or std.ascii.isDigit(s[l.pos]))) l.pos += 1;
        } else if (std.ascii.isDigit(c)) {
            while (l.pos < s.len and std.ascii.isDigit(s[l.pos])) l.pos += 1;
        } else if (c == '\'') {
            while (l.pos < s.len and s[l.pos] != '\'') l.pos += 1;
            if (l.pos == s.len) {
                l.valid = false;
            } else {
                l.pos += 1;
            }
        } else if ((c == '<' or c == '>') and l.pos < s.len and s[l.pos] == '=') l.pos += 1;
        l.token = s[start..l.pos];
    }

    fn eat(l: *Lexer, t: Text) bool {
        if (!std.ascii.eqlIgnoreCase(l.token, t)) return false;
        l.step();
        return true;
    }

    fn ident(l: *Lexer) !Text {
        const t = l.token;
        if (t.len == 0 or !alpha(t[0])) return bad;
        l.step();
        return t;
    }

    fn number(l: *Lexer) !u32 {
        const t = l.token;
        if (t.len == 0 or !std.ascii.isDigit(t[0])) return bad;
        var n: u64 = 0;
        for (t) |c| {
            n = n * 10 + c - '0';
            if (n > 0xffffffff) return bad;
        }
        l.step();
        return @intCast(n);
    }

    fn expression(l: *Lexer, a: A, code: *List(Node), minimum: u8, depth: usize) error{ InvalidSql, OutOfMemory }!void {
        if (depth >= cat.max_fields or code.items.len >= 64) return bad;
        if (l.eat("(")) {
            try l.expression(a, code, 0, depth + 1);
            if (!l.eat(")")) return bad;
        } else if (l.token.len > 0 and std.ascii.isDigit(l.token[0])) {
            try code.append(a, .{ .op = .literal, .value = try l.number() });
        } else {
            try code.append(a, .{ .op = .column, .name = try l.ident() });
        }
        while (l.token.len == 1) {
            const op: Op = switch (l.token[0]) {
                '+' => .add,
                '-' => .sub,
                '*' => .mul,
                '/' => .quot,
                else => break,
            };
            const prec: u8 = if (op == .add or op == .sub) 1 else 2;
            if (prec <= minimum) break;
            l.step();
            try l.expression(a, code, prec, depth + 1);
            try code.append(a, .{ .op = op });
        }
        if (code.items.len > 64) return bad;
    }

    fn field(l: *Lexer, a: A, f: *Field) !void {
        f.agg = if (l.eat("sum")) .sum else if (l.eat("avg")) .avg else if (l.eat("count")) .count else .key;
        if (f.agg != .key and !l.eat("(")) return bad;
        if (f.agg == .count) {
            if (!l.eat("*")) return bad;
        } else try l.expression(a, &f.expr, 0, 0);
        if (f.agg != .key and !l.eat(")")) return bad;
        if (l.eat("as")) {
            f.alias = try l.ident();
        } else if (f.agg == .key and f.expr.items.len == 1) {
            f.alias = f.expr.items[0].name;
        }
        if (f.alias.len == 0) return bad;
    }
};

pub const Query = struct {
    from: Text = "",
    fields: List(Field) = .{},
    joins: List(Link) = .{},
    filters: List(Predicate) = .{},
    groups: List(Text) = .{},
    order: List(Order) = .{},
    limit: usize = 1000000,

    pub fn deinit(q: *Query, a: A) void {
        for (q.fields.items) |*f| f.expr.deinit(a);
        q.fields.deinit(a);
        q.joins.deinit(a);
        q.filters.deinit(a);
        q.groups.deinit(a);
        q.order.deinit(a);
    }

    pub fn parse(q: *Query, a: A, sql: Text) !void {
        var l = Lexer{ .sql = sql };
        l.step();
        if (!l.eat("select")) return bad;
        while (true) {
            if (q.fields.items.len >= cat.max_fields) return bad;
            var f = Field{};
            errdefer f.expr.deinit(a);
            try l.field(a, &f);
            for (q.fields.items) |prev| if (std.ascii.eqlIgnoreCase(prev.alias, f.alias)) return bad;
            try q.fields.append(a, f);
            if (!l.eat(",")) break;
        }
        if (!l.eat("from")) return bad;
        q.from = try l.ident();
        while (l.eat("join")) {
            var link = Link{ .name = try l.ident() };
            if (!l.eat("on")) return bad;
            while (true) {
                if (link.keys >= 2) return bad;
                link.left[link.keys] = try l.ident();
                if (!l.eat("=")) return bad;
                link.right[link.keys] = try l.ident();
                link.keys += 1;
                if (!l.eat("and")) break;
            }
            try q.joins.append(a, link);
        }
        if (l.eat("where")) {
            while (true) {
                const name = try l.ident();
                const op: Test = if (l.eat("=")) .eq else if (l.eat("<")) .lt else if (l.eat("<=")) .le else if (l.eat(">")) .gt else if (l.eat(">=")) .ge else if (l.eat("like")) .contains else return bad;
                var f = Predicate{ .name = name, .op = op };
                if (l.token.len >= 2 and l.token[0] == '\'') {
                    f.literal = l.token[1 .. l.token.len - 1];
                    l.step();
                } else f.number = try l.number();
                try q.filters.append(a, f);
                if (!l.eat("and")) break;
            }
        }
        if (l.eat("group")) {
            if (!l.eat("by")) return bad;
            while (true) {
                try q.groups.append(a, try l.ident());
                if (!l.eat(",")) break;
            }
        }
        if (l.eat("order")) {
            if (!l.eat("by")) return bad;
            while (true) {
                const alias = try l.ident();
                const desc = l.eat("desc");
                if (!desc) _ = l.eat("asc");
                try q.order.append(a, .{ .alias = alias, .desc = desc });
                if (!l.eat(",")) break;
            }
        }
        if (l.eat("limit")) q.limit = try l.number();
        _ = l.eat(";");
        if (!l.valid or l.token.len != 0) return bad;
    }

    pub fn fieldId(q: *const Query, name: Text) !usize {
        for (q.fields.items, 0..) |f, i| if (std.ascii.eqlIgnoreCase(f.alias, name)) return i;
        return bad;
    }
};
