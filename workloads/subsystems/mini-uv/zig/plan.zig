const std = @import("std");
const idx = @import("index.zig");
const tr = @import("trail.zig");
const Allocator = std.mem.Allocator;
const List = std.ArrayList;
const none = tr.none;

fn enqueue(heap: *List(usize), pkg: usize) !void {
    var i = heap.items.len;
    try heap.append(pkg);
    while (i != 0) {
        const parent = (i - 1) / 2;
        if (heap.items[parent] <= pkg) break;
        heap.items[i] = heap.items[parent];
        i = parent;
    }
    heap.items[i] = pkg;
}

fn pop(heap: *List(usize)) ?usize {
    if (heap.items.len == 0) return null;
    const result = heap.items[0];
    const last = heap.pop().?;
    if (heap.items.len == 0) return result;
    var i: usize = 0;
    while (i * 2 + 1 < heap.items.len) {
        var child = i * 2 + 1;
        if (child + 1 < heap.items.len and heap.items[child + 1] < heap.items[child]) child += 1;
        if (last <= heap.items[child]) break;
        heap.items[i] = heap.items[child];
        i = child;
    }
    heap.items[i] = last;
    return result;
}

const Dependent = struct { pkg: usize, next: usize };

pub const Plan = struct {
    a: Allocator,
    selected: []usize,
    order: List(usize),

    pub fn deinit(plan: *Plan) void {
        plan.a.free(plan.selected);
        plan.order.deinit();
    }

    // Visit only the installation closure. Reverse edges plus the ready
    // min-heap make ties independent of insertion and backtracking order.
    pub fn build(a: Allocator, db: *const idx.Index, trail: *const tr.Trail, roots: idx.Span) !Plan {
        const n = db.packages.items.len;
        const selected = try tr.filled(usize, a, n, none);
        errdefer a.free(selected);
        const head = try tr.filled(usize, a, n, none);
        defer a.free(head);
        const waiting = try tr.filled(usize, a, n, 0);
        defer a.free(waiting);
        var visit = List(usize).init(a);
        defer visit.deinit();
        var ready = List(usize).init(a);
        defer ready.deinit();
        var links = List(Dependent).init(a);
        defer links.deinit();
        var count: usize = 0;

        for (db.edges.items[roots.start..roots.end]) |e| {
            if (e.allowed & trail.domains[e.pkg] == 0) return error.BadPlan;
            try visit.append(e.pkg);
        }
        while (visit.pop()) |p| {
            if (selected[p] != none) continue;
            const m = trail.domains[p];
            if (m & 1 != 0 or m == 0 or m & (m - 1) != 0) return error.BadPlan;
            selected[p] = db.packages.items[p].releases.start + trail.highest(p);
            count += 1;
            const deps = db.releases.items[selected[p]].edges;
            for (db.edges.items[deps.start..deps.end]) |e| {
                if (e.allowed & trail.domains[e.pkg] == 0) return error.BadPlan;
                try links.append(.{ .pkg = p, .next = head[e.pkg] });
                head[e.pkg] = links.items.len - 1;
                waiting[p] += 1;
                try visit.append(e.pkg);
            }
            if (waiting[p] == 0) try enqueue(&ready, p);
        }
        var order = try List(usize).initCapacity(a, count);
        errdefer order.deinit();
        while (pop(&ready)) |p| {
            try order.append(p);
            var cursor = head[p];
            while (cursor != none) {
                const d = links.items[cursor];
                waiting[d.pkg] -= 1;
                if (waiting[d.pkg] == 0) try enqueue(&ready, d.pkg);
                cursor = d.next;
            }
        }
        if (order.items.len != count) return error.Cycle;
        return .{ .a = a, .selected = selected, .order = order };
    }
};
