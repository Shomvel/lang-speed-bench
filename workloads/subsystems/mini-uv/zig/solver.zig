const std = @import("std");
const idx = @import("index.zig");
const tr = @import("trail.zig");
const Allocator = std.mem.Allocator;
const List = std.ArrayList;
const none = tr.none;
const Term = tr.Term;
const Link = struct { clause: usize, previous: usize };

pub const Solver = struct {
    a: Allocator,
    db: *const idx.Index,
    trail: tr.Trail,
    clauses: List(idx.Span),
    terms: List(Term),
    links: List(Link),
    heads: []usize,
    pending: List(usize),

    pub fn init(a: Allocator, db: *const idx.Index) !Solver {
        const heads = try tr.filled(usize, a, db.packages.items.len, none);
        errdefer a.free(heads);
        return .{
            .a = a,
            .db = db,
            .trail = try tr.Trail.init(a, db),
            .clauses = List(idx.Span).init(a),
            .terms = List(Term).init(a),
            .links = List(Link).init(a),
            .heads = heads,
            .pending = List(usize).init(a),
        };
    }
    pub fn deinit(s: *Solver) void {
        s.trail.deinit();
        s.clauses.deinit();
        s.terms.deinit();
        s.links.deinit();
        s.a.free(s.heads);
        s.pending.deinit();
    }
    fn add(s: *Solver, src: []const Term) !void {
        const id = s.clauses.items.len;
        const start = s.terms.items.len;
        for (src) |t| {
            if (t.mask == s.db.packages.items[t.pkg].universe()) continue;
            try s.links.append(.{ .clause = id, .previous = s.heads[t.pkg] });
            s.heads[t.pkg] = s.terms.items.len;
            try s.terms.append(t);
        }
        try s.clauses.append(.{ .start = start, .end = s.terms.items.len });
        try s.pending.append(id);
    }
    fn assign(s: *Solver, p: usize, mask: u64, cause: usize) !void {
        try s.trail.assign(p, mask, cause);
        var cursor = s.heads[p];
        while (cursor != none) {
            const link = s.links.items[cursor];
            try s.pending.append(link.clause);
            cursor = link.previous;
        }
    }

    // Incompatibilities are forbidden conjunctions: a single unknown term
    // must be made false if all the other terms are already true.
    fn propagate(s: *Solver, id: usize) !bool {
        const span = s.clauses.items[id];
        var unit: ?Term = null;
        for (s.terms.items[span.start..span.end]) |t| {
            const m = s.trail.domains[t.pkg];
            if (m & t.mask == 0) return true;
            if (m & ~t.mask != 0) {
                if (unit != null) return true;
                unit = t;
            }
        }
        if (unit) |t| {
            try s.assign(t.pkg, s.trail.domains[t.pkg] & ~t.mask, id);
            return true;
        }
        return false;
    }

    // Preserve the residual pivot whenever the two terms do not cover
    // its entire universe. Other repeated package terms intersect.
    fn derive(s: *const Solver, conflict: *List(Term), pivot: usize, cause: usize) !void {
        const span = s.clauses.items[cause];
        var found = false;
        for (s.terms.items[span.start..span.end]) |t| {
            if (t.pkg == pivot) found = true;
            for (conflict.items) |*old| {
                if (old.pkg != t.pkg) continue;
                if (t.pkg == pivot) old.mask |= t.mask else old.mask &= t.mask;
                break;
            } else try conflict.append(t);
        }
        if (!found) return error.BadProof;
        var end: usize = 0;
        for (conflict.items) |t| {
            if (t.mask == s.db.packages.items[t.pkg].universe()) continue;
            conflict.items[end] = t;
            end += 1;
        }
        conflict.shrinkRetainingCapacity(end);
    }
    fn resolveConflict(s: *Solver, id: usize) !bool {
        const span = s.clauses.items[id];
        var conflict = List(Term).init(s.a);
        defer conflict.deinit();
        try conflict.appendSlice(s.terms.items[span.start..span.end]);
        var derived = false;
        while (conflict.items.len != 0) {
            var latest: usize = 0;
            var previous: usize = 0;
            var pivot: usize = none;
            for (conflict.items) |term| {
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
                s.pending.clearRetainingCapacity();
                try s.pending.ensureTotalCapacity(s.clauses.items.len);
                for (0..s.clauses.items.len) |i| s.pending.appendAssumeCapacity(i);
                if (derived) try s.add(conflict.items);
                return true;
            }
            if (last.cause == none) return error.BadProof;
            try s.derive(&conflict, pivot, last.cause);
            derived = true;
        }
        return false;
    }
    fn decide(s: *Solver, p: usize) !void {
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
                .{ .pkg = e.pkg, .mask = s.db.packages.items[e.pkg].universe() ^ e.allowed },
            });
        }
    }
    pub fn solve(s: *Solver, project: idx.Project) !bool {
        for (s.db.edges.items[project.edges.start..project.edges.end]) |e| {
            try s.add(&.{.{ .pkg = e.pkg, .mask = s.db.packages.items[e.pkg].universe() ^ e.allowed }});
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
