const std = @import("std");
const idx = @import("index.zig");
const tr = @import("trail.zig");
const Allocator = std.mem.Allocator;
const List = std.ArrayListUnmanaged;
const none = tr.none;
const Term = tr.Term;
const Link = struct { clause: u32, previous: u32 };

pub const Solver = struct {
    a: Allocator,
    db: *const idx.Index,
    trail: tr.Trail,
    clauses: List(idx.Span) = .{},
    terms: List(Term) = .{},
    links: List(Link) = .{},
    heads: []u32,
    pending: List(u32) = .{},
    conflict: List(Term) = .{},

    pub fn init(a: Allocator, db: *const idx.Index) !Solver {
        const heads = try tr.filled(u32, a, db.packages.items.len, none);
        errdefer a.free(heads);
        return .{
            .a = a,
            .db = db,
            .trail = try tr.Trail.init(a, db),
            .heads = heads,
        };
    }
    pub fn deinit(s: *Solver) void {
        s.trail.deinit(s.a);
        s.clauses.deinit(s.a);
        s.terms.deinit(s.a);
        s.links.deinit(s.a);
        s.a.free(s.heads);
        s.pending.deinit(s.a);
        s.conflict.deinit(s.a);
    }
    fn add(s: *Solver, src: []const Term) !void {
        const id: u32 = @intCast(s.clauses.items.len);
        const start: u32 = @intCast(s.terms.items.len);
        for (src) |t| {
            if (t.mask == s.db.packages.items[t.pkg].universe) continue;
            try s.links.append(s.a, .{ .clause = id, .previous = s.heads[t.pkg] });
            s.heads[t.pkg] = @intCast(s.terms.items.len);
            try s.terms.append(s.a, t);
        }
        try s.clauses.append(s.a, .{ .start = start, .end = @intCast(s.terms.items.len) });
        try s.pending.append(s.a, id);
    }
    fn assign(s: *Solver, p: u32, mask: u64, cause: u32) !void {
        try s.trail.assign(s.a, p, mask, cause);
        var cursor = s.heads[p];
        while (cursor != none) {
            const link = s.links.items[cursor];
            try s.pending.append(s.a, link.clause);
            cursor = link.previous;
        }
    }

    // Incompatibilities are forbidden conjunctions: a single unknown term
    // must be made false if all the other terms are already true.
    fn propagate(s: *Solver, id: u32) !bool {
        const span = s.clauses.items[id];
        const domains = s.trail.domains;
        var unit: ?Term = null;
        for (s.terms.items[span.start..span.end]) |t| {
            const m = domains[t.pkg];
            if (m & t.mask == 0) return true;
            if (m & ~t.mask != 0) {
                if (unit != null) return true;
                unit = t;
            }
        }
        if (unit) |t| {
            try s.assign(t.pkg, domains[t.pkg] & ~t.mask, id);
            return true;
        }
        return false;
    }

    // Preserve the residual pivot whenever the two terms do not cover
    // its entire universe. Other repeated package terms intersect.
    fn derive(s: *Solver, pivot: u32, cause: u32) !void {
        const span = s.clauses.items[cause];
        var found = false;
        for (s.terms.items[span.start..span.end]) |t| {
            if (t.pkg == pivot) {
                found = true;
                var matched = false;
                for (s.conflict.items, 0..) |*old, pos| {
                    if (old.pkg != pivot) continue;
                    old.mask |= t.mask;
                    if (old.mask == s.db.packages.items[pivot].universe) {
                        _ = s.conflict.orderedRemove(pos);
                    }
                    matched = true;
                    break;
                }
                if (!matched and t.mask != s.db.packages.items[pivot].universe) {
                    try s.conflict.append(s.a, t);
                }
                continue;
            }
            for (s.conflict.items) |*old| {
                if (old.pkg != t.pkg) continue;
                old.mask &= t.mask;
                break;
            } else try s.conflict.append(s.a, t);
        }
        if (!found) return error.BadProof;
    }
    fn resolveConflict(s: *Solver, id: u32) !bool {
        const span = s.clauses.items[id];
        s.conflict.clearRetainingCapacity();
        try s.conflict.appendSlice(s.a, s.terms.items[span.start..span.end]);
        var derived = false;
        while (s.conflict.items.len != 0) {
            var latest: u32 = 0;
            var previous: u32 = 0;
            var pivot: u32 = none;
            for (s.conflict.items) |term| {
                const i = try s.trail.satisfier(term);
                if (pivot == none or i > latest) {
                    if (pivot != none) previous = @max(previous, s.trail.history.items[latest].level);
                    latest = i;
                    pivot = term.pkg;
                } else previous = @max(previous, s.trail.history.items[i].level);
            }
            const last = s.trail.history.items[latest];
            if (previous < last.level) {
                s.trail.backtrack(previous);
                const nclauses = s.clauses.items.len;
                s.pending.clearRetainingCapacity();
                try s.pending.ensureTotalCapacity(s.a, nclauses + @intFromBool(derived));
                for (0..nclauses) |i| s.pending.appendAssumeCapacity(@intCast(i));
                if (derived) try s.add(s.conflict.items);
                return true;
            }
            if (last.cause == none) return error.BadProof;
            try s.derive(pivot, last.cause);
            derived = true;
        }
        return false;
    }
    fn decide(s: *Solver, p: u32) !void {
        const version = s.trail.highest(p);
        const bit = @as(u64, 2) << @intCast(version);
        if (s.trail.domains[p] != bit) {
            s.trail.level += 1;
            try s.assign(p, bit, none);
        }
        if (s.trail.expanded[p] & bit != 0) return;
        s.trail.expanded[p] |= bit;
        const i = s.db.packages.items[p].releases.start + version;
        const deps = s.db.releases.items[i].edges;
        for (s.db.edges.items[deps.start..deps.end]) |e| {
            try s.add(&.{
                .{ .pkg = p, .mask = bit },
                .{ .pkg = e.pkg, .mask = s.db.packages.items[e.pkg].universe ^ e.allowed },
            });
        }
    }
    pub fn solve(s: *Solver, project: idx.Project) !bool {
        for (s.db.edges.items[project.edges.start..project.edges.end]) |e| {
            try s.add(&.{.{ .pkg = e.pkg, .mask = s.db.packages.items[e.pkg].universe ^ e.allowed }});
        }
        while (true) {
            while (s.pending.pop()) |id| {
                if (!try s.propagate(id) and !try s.resolveConflict(id)) return false;
            }
            const p = s.trail.choose();
            if (p == none) return true;
            try s.decide(p);
        }
    }
};
