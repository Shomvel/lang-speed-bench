const std = @import("std");
const Allocator = std.mem.Allocator;
const List = std.ArrayList;
const Index = @import("index.zig").Index;

pub const none = std.math.maxInt(usize);
pub const Term = struct { pkg: usize, mask: u64 };
const Change = struct {
    pkg: usize,
    previous: usize,
    before: u64,
    cause: usize,
    level: usize,
};

pub fn filled(comptime T: type, a: Allocator, n: usize, x: T) ![]T {
    const values = try a.alloc(T, n);
    @memset(values, x);
    return values;
}

pub const Trail = struct {
    a: Allocator,
    domains: []u64,
    expanded: []u64,
    touched: List(usize),
    seen: []bool,
    heads: []usize,
    history: List(Change),
    level: usize = 0,

    pub fn init(a: Allocator, db: *const Index) !Trail {
        const n = db.packages.items.len;
        const domains = try a.alloc(u64, n);
        errdefer a.free(domains);
        for (domains, db.packages.items) |*m, p| m.* = p.universe();
        const expanded = try filled(u64, a, n, 0);
        errdefer a.free(expanded);
        const seen = try filled(bool, a, n, false);
        errdefer a.free(seen);
        return .{
            .a = a,
            .domains = domains,
            .expanded = expanded,
            .touched = List(usize).init(a),
            .seen = seen,
            .heads = try filled(usize, a, n, none),
            .history = List(Change).init(a),
        };
    }
    pub fn deinit(t: *Trail) void {
        t.a.free(t.domains);
        t.a.free(t.expanded);
        t.touched.deinit();
        t.a.free(t.seen);
        t.a.free(t.heads);
        t.history.deinit();
    }
    pub fn assign(t: *Trail, p: usize, mask: u64, cause: usize) !void {
        if (!t.seen[p]) {
            try t.touched.append(p);
            t.seen[p] = true;
        }
        try t.history.append(.{
            .pkg = p,
            .previous = t.heads[p],
            .before = t.domains[p],
            .cause = cause,
            .level = t.level,
        });
        t.heads[p] = t.history.items.len - 1;
        t.domains[p] = mask;
    }
    pub fn backtrack(t: *Trail, target: usize) void {
        while (t.history.items.len != 0 and t.history.getLast().level > target) {
            const h = t.history.pop().?;
            t.domains[h.pkg] = h.before;
            t.heads[h.pkg] = h.previous;
        }
        t.level = target;
    }
    /// Earliest assignment sufficient to imply this term.
    pub fn satisfier(t: *const Trail, term: Term) !usize {
        var i = t.heads[term.pkg];
        while (i != none) {
            const h = t.history.items[i];
            if (h.before & ~term.mask != 0) return i;
            i = h.previous;
        }
        return error.BadProof;
    }
    pub fn choose(t: *const Trail) usize {
        var best: usize = none;
        for (t.touched.items) |p| {
            const m = t.domains[p];
            if (m & 1 != 0 or (m & (m - 1) == 0 and t.expanded[p] & m != 0)) continue;
            best = @min(best, p);
        }
        return best;
    }
    pub fn highest(t: *const Trail, p: usize) usize {
        var m = t.domains[p] >> 1;
        var i: usize = 0;
        while (m > 1) {
            m >>= 1;
            i += 1;
        }
        return i;
    }
};
