const std = @import("std");
const Allocator = std.mem.Allocator;
const List = std.ArrayListUnmanaged;
const Index = @import("index.zig").Index;

pub const none: u32 = std.math.maxInt(u32);
pub const Term = struct { pkg: u32, mask: u64 };
const Change = struct {
    pkg: u32,
    previous: u32,
    cause: u32,
    level: u32,
    before: u64,
};

pub fn filled(comptime T: type, a: Allocator, n: usize, x: T) ![]T {
    const values = try a.alloc(T, n);
    @memset(values, x);
    return values;
}

pub const Trail = struct {
    domains: []u64,
    expanded: []u64,
    touched: List(u32) = .{},
    seen: []bool,
    heads: []u32,
    history: List(Change) = .{},
    level: u32 = 0,

    pub fn init(a: Allocator, db: *const Index) !Trail {
        const n = db.packages.items.len;
        const domains = try a.alloc(u64, n);
        errdefer a.free(domains);
        for (domains, db.packages.items) |*m, p| m.* = p.universe;
        const expanded = try filled(u64, a, n, 0);
        errdefer a.free(expanded);
        const seen = try filled(bool, a, n, false);
        errdefer a.free(seen);
        return .{
            .domains = domains,
            .expanded = expanded,
            .seen = seen,
            .heads = try filled(u32, a, n, none),
        };
    }
    pub fn deinit(t: *Trail, a: Allocator) void {
        a.free(t.domains);
        a.free(t.expanded);
        t.touched.deinit(a);
        a.free(t.seen);
        a.free(t.heads);
        t.history.deinit(a);
    }
    pub fn assign(t: *Trail, a: Allocator, p: u32, mask: u64, cause: u32) !void {
        if (!t.seen[p]) {
            try t.touched.append(a, p);
            t.seen[p] = true;
        }
        try t.history.append(a, .{
            .pkg = p,
            .previous = t.heads[p],
            .cause = cause,
            .level = t.level,
            .before = t.domains[p],
        });
        t.heads[p] = @intCast(t.history.items.len - 1);
        t.domains[p] = mask;
    }
    pub fn backtrack(t: *Trail, target: u32) void {
        while (t.history.items.len != 0 and t.history.getLast().level > target) {
            const h = t.history.pop().?;
            t.domains[h.pkg] = h.before;
            t.heads[h.pkg] = h.previous;
        }
        t.level = target;
    }
    /// Earliest assignment sufficient to imply this term.
    pub fn satisfier(t: *const Trail, term: Term) !u32 {
        var i = t.heads[term.pkg];
        while (i != none) {
            const h = t.history.items[i];
            if (h.before & ~term.mask != 0) return i;
            i = h.previous;
        }
        return error.BadProof;
    }
    pub fn choose(t: *const Trail) u32 {
        var best: u32 = none;
        for (t.touched.items) |p| {
            if (p >= best) continue;
            const m = t.domains[p];
            if (m & 1 != 0 or (m & (m - 1) == 0 and t.expanded[p] & m != 0)) continue;
            best = p;
        }
        return best;
    }
    pub fn highest(t: *const Trail, p: u32) u32 {
        return 62 - @as(u32, @clz(t.domains[p]));
    }
};
