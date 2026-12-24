const std = @import("std");
const cat = @import("catalog.zig");
const parser = @import("syntax.zig");
const vec = @import("vectors.zig");
const Plan = @import("plan.zig").Plan;
const A = cat.A;
const List = cat.List;
const Cell = cat.Cell;

const Group = struct {
    hash: u32 = 0,
    count: u32 = 0,
    values: [cat.max_fields]Cell = @splat(0),
};

pub const Groups = struct {
    slots: List(u32) = .{},
    rows: List(Group) = .{},

    pub fn init(g: *Groups, a: A, p: *const Plan) !void {
        try g.slots.resize(a, 16);
        @memset(g.slots.items, 0);
        if (p.keys.items.len == 0) {
            try g.rows.append(a, .{});
            g.slots.items[0] = 1;
        }
    }

    pub fn deinit(g: *Groups, a: A) void {
        g.slots.deinit(a);
        g.rows.deinit(a);
    }

    fn grow(g: *Groups, a: A) !void {
        try g.slots.resize(a, g.slots.items.len * 2);
        @memset(g.slots.items, 0);
        const mask = g.slots.items.len - 1;
        for (g.rows.items, 0..) |*row, i| {
            var pos = vec.bucket(row.hash, mask);
            while (g.slots.items[pos] != 0) pos = (pos + 1) & mask;
            g.slots.items[pos] = @intCast(i + 1);
        }
    }

    fn lookup(g: *Groups, a: A, p: *const Plan, b: *const vec.Batch, i: usize) !*Group {
        if (g.rows.items.len * 2 >= g.slots.items.len) try g.grow(a);
        var hash: u32 = 0;
        for (p.keys.items) |k| hash = vec.hashNext(hash, @truncate(@as(u64, @bitCast(b.results[k][i]))));
        const mask = g.slots.items.len - 1;
        var pos = vec.bucket(hash, mask);
        while (g.slots.items[pos] != 0) {
            const row = &g.rows.items[g.slots.items[pos] - 1];
            var equal = true;
            for (p.keys.items) |k| {
                if (row.values[k] != b.results[k][i]) {
                    equal = false;
                    break;
                }
            }
            if (equal) return row;
            pos = (pos + 1) & mask;
        }
        const row = try g.rows.addOne(a);
        row.* = .{ .hash = hash };
        for (p.keys.items) |k| row.values[k] = b.results[k][i];
        g.slots.items[pos] = @intCast(g.rows.items.len);
        return row;
    }

    pub fn sql_aggregate(g: *Groups, a: A, p: *const Plan, q: *const parser.Query, b: *const vec.Batch) !void {
        for (0..b.n) |i| {
            const row = try g.lookup(a, p, b, i);
            row.count += 1;
            for (q.fields.items, 0..) |*field, k| {
                switch (field.agg) {
                    .key => {},
                    .count => row.values[k] = row.count,
                    else => row.values[k] += b.results[k][i],
                }
            }
        }
    }

    fn before(g: *const Groups, p: *const Plan, x: u32, y: u32) bool {
        for (p.order.items) |key| {
            const l = g.rows.items[x].values[key.field];
            const r = g.rows.items[y].values[key.field];
            if (l != r) return if (key.desc) l > r else l < r;
        }
        return x < y;
    }

    fn sift(g: *const Groups, p: *const Plan, heap: []u32) void {
        var i: usize = 0;
        while (2 * i + 1 < heap.len) {
            var k = 2 * i + 1;
            if (k + 1 < heap.len and g.before(p, heap[k], heap[k + 1])) k += 1;
            if (!g.before(p, heap[i], heap[k])) break;
            std.mem.swap(u32, &heap[i], &heap[k]);
            i = k;
        }
    }

    fn topN(g: *const Groups, a: A, p: *const Plan, limit: usize, h: *List(u32)) !void {
        if (limit == 0) return;
        for (0..g.rows.items.len) |idx| {
            const i: u32 = @intCast(idx);
            if (h.items.len < limit) {
                var j = h.items.len;
                try h.append(a, i);
                while (j > 0 and g.before(p, h.items[(j - 1) / 2], h.items[j])) {
                    std.mem.swap(u32, &h.items[(j - 1) / 2], &h.items[j]);
                    j = (j - 1) / 2;
                }
            } else if (g.before(p, i, h.items[0])) {
                h.items[0] = i;
                g.sift(p, h.items);
            }
        }
        var n = h.items.len;
        while (n > 1) : (n -= 1) {
            std.mem.swap(u32, &h.items[0], &h.items[n - 1]);
            g.sift(p, h.items[0 .. n - 1]);
        }
    }

    pub fn render(g: *const Groups, a: A, db: *const cat.Catalog, p: *const Plan, q: *const parser.Query, out: *List(u8)) !void {
        var heap = List(u32){};
        defer heap.deinit(a);
        try g.topN(a, p, q.limit, &heap);
        const writer = out.writer(a);
        for (heap.items) |id| {
            const row = &g.rows.items[id];
            for (q.fields.items, 0..) |*f, k| {
                if (k > 0) try writer.writeByte('|');
                const x = row.values[k];
                if (row.count == 0 and f.agg != .count) {
                    try writer.writeAll("NULL");
                } else if (f.text) {
                    try writer.writeAll(db.dict.items[@intCast(x)]);
                } else if (f.agg == .avg) {
                    const scaled = @as(f64, @floatFromInt(x)) / @as(f64, @floatFromInt(row.count)) * 10000.0 + 0.5;
                    if (x < 0 or scaled >= 9223372036854775808.0) return cat.bad;
                    const n: u64 = @intFromFloat(scaled);
                    try writer.print("{d}.{d:0>4}", .{ n / 10000, n % 10000 });
                } else try writer.print("{d}", .{x});
            }
            try writer.writeByte('\n');
        }
        try writer.writeByte('\n');
    }
};
