const std = @import("std");
const idx = @import("index.zig");
const tr = @import("trail.zig");
const Allocator = std.mem.Allocator;
const List = std.ArrayListUnmanaged;
const none = tr.none;

fn enqueue(a: Allocator, heap: *List(u32), pkg: u32) !void {
    var i = heap.items.len;
    try heap.append(a, pkg);
    while (i != 0) {
        const parent = (i - 1) / 2;
        if (heap.items[parent] <= pkg) break;
        heap.items[i] = heap.items[parent];
        i = parent;
    }
    heap.items[i] = pkg;
}

fn pop(heap: *List(u32)) ?u32 {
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

const Dependent = struct { pkg: u32, next: u32 };

pub const Plan = struct {
    selected: []u32,
    order: List(u32),

    pub fn deinit(plan: *Plan, a: Allocator) void {
        a.free(plan.selected);
        plan.order.deinit(a);
    }

    // Visit only the installation closure. Reverse edges plus the ready
    // min-heap make ties independent of insertion and backtracking order.
    pub fn build(a: Allocator, db: *const idx.Index, trail: *const tr.Trail, roots: idx.Span) !Plan {
        const n = db.packages.items.len;
        const selected = try tr.filled(u32, a, n, none);
        errdefer a.free(selected);
        const head = try tr.filled(u32, a, n, none);
        defer a.free(head);
        const waiting = try tr.filled(u32, a, n, 0);
        defer a.free(waiting);
        var visit = List(u32){};
        defer visit.deinit(a);
        var ready = List(u32){};
        defer ready.deinit(a);
        var links = List(Dependent){};
        defer links.deinit(a);
        var count: usize = 0;

        for (db.edges.items[roots.start..roots.end]) |e| {
            if (e.allowed & trail.domains[e.pkg] == 0) return error.BadPlan;
            try visit.append(a, e.pkg);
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
                try links.append(a, .{ .pkg = p, .next = head[e.pkg] });
                head[e.pkg] = @intCast(links.items.len - 1);
                waiting[p] += 1;
                try visit.append(a, e.pkg);
            }
            if (waiting[p] == 0) try enqueue(a, &ready, p);
        }
        var order = try List(u32).initCapacity(a, count);
        errdefer order.deinit(a);
        while (pop(&ready)) |p| {
            order.appendAssumeCapacity(p);
            var cursor = head[p];
            while (cursor != none) {
                const d = links.items[cursor];
                waiting[d.pkg] -= 1;
                if (waiting[d.pkg] == 0) try enqueue(a, &ready, d.pkg);
                cursor = d.next;
            }
        }
        if (order.items.len != count) return error.Cycle;
        return .{ .selected = selected, .order = order };
    }
};
