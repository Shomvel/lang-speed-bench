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
    sum_fields: [cat.max_fields]usize = undefined,
    sum_len: usize = 0,
    count_fields: [cat.max_fields]usize = undefined,
    count_len: usize = 0,

    pub fn init(g: *Groups, a: A, p: *const Plan, q: *const parser.Query) !void {
        for (q.fields.items, 0..) |*f, k| {
            switch (f.agg) {
                .count => {
                    g.count_fields[g.count_len] = k;
                    g.count_len += 1;
                },
                .key => {},
                .sum, .avg => {
                    g.sum_fields[g.sum_len] = k;
                    g.sum_len += 1;
                },
            }
        }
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

    fn insertGroup(g: *Groups, a: A, p: *const Plan, b: *const vec.Batch, row_i: usize, hash: u32, pos_in: usize) !u32 {
        var pos = pos_in;
        if (g.rows.items.len * 2 >= g.slots.items.len) {
            try g.grow(a);
            const mask = g.slots.items.len - 1;
            pos = vec.bucket(hash, mask);
            while (g.slots.items[pos] != 0) pos = (pos + 1) & mask;
        }
        const idx: u32 = @intCast(g.rows.items.len);
        const row = try g.rows.addOne(a);
        row.* = .{ .hash = hash };
        for (p.keys.items) |k| row.values[k] = b.results[k][row_i];
        g.slots.items[pos] = idx + 1;
        return idx;
    }

    fn resolveKeys(g: *Groups, comptime arity: usize, a: A, p: *const Plan, b: *const vec.Batch, group_ids: []u32) !void {
        const k0 = p.keys.items[0];
        const k1 = if (arity >= 2) p.keys.items[1] else k0;
        const k2 = if (arity >= 3) p.keys.items[2] else k0;
        const r0 = &b.results[k0];
        const r1 = if (arity >= 2) &b.results[k1] else r0;
        const r2 = if (arity >= 3) &b.results[k2] else r0;
        for (0..b.n) |i| {
            const v0 = r0[i];
            const v1 = if (arity >= 2) r1[i] else 0;
            const v2 = if (arity >= 3) r2[i] else 0;
            var hash: u32 = @truncate(@as(u64, @bitCast(v0)));
            if (arity >= 2) hash = vec.hashNext(hash, @truncate(@as(u64, @bitCast(v1))));
            if (arity >= 3) hash = vec.hashNext(hash, @truncate(@as(u64, @bitCast(v2))));
            const mask = g.slots.items.len - 1;
            var pos = vec.bucket(hash, mask);
            const idx: u32 = while (g.slots.items[pos] != 0) {
                const cand = g.slots.items[pos] - 1;
                const row = &g.rows.items[cand];
                if (row.values[k0] == v0 and
                    (arity < 2 or row.values[k1] == v1) and
                    (arity < 3 or row.values[k2] == v2))
                {
                    break cand;
                }
                pos = (pos + 1) & mask;
            } else try g.insertGroup(a, p, b, i, hash, pos);
            g.rows.items[idx].count += 1;
            group_ids[i] = idx;
        }
    }

    pub fn sql_aggregate(g: *Groups, a: A, p: *const Plan, b: *const vec.Batch) !void {
        const n = b.n;
        if (p.keys.items.len == 0) {
            const row = &g.rows.items[0];
            row.count += @intCast(n);
            for (g.sum_fields[0..g.sum_len]) |k| {
                var acc: Cell = 0;
                for (b.results[k][0..n]) |val| acc += val;
                row.values[k] += acc;
            }
            return;
        }

        var group_ids: [cat.width]u32 = undefined;
        switch (p.keys.items.len) {
            1 => try g.resolveKeys(1, a, p, b, &group_ids),
            2 => try g.resolveKeys(2, a, p, b, &group_ids),
            3 => try g.resolveKeys(3, a, p, b, &group_ids),
            else => {
                for (0..n) |i| {
                    var hash: u32 = 0;
                    for (p.keys.items) |k| {
                        hash = vec.hashNext(hash, @truncate(@as(u64, @bitCast(b.results[k][i]))));
                    }
                    const mask = g.slots.items.len - 1;
                    var pos = vec.bucket(hash, mask);
                    const idx: u32 = while (g.slots.items[pos] != 0) {
                        const cand = g.slots.items[pos] - 1;
                        const row = &g.rows.items[cand];
                        var equal = true;
                        for (p.keys.items) |k| {
                            if (row.values[k] != b.results[k][i]) {
                                equal = false;
                                break;
                            }
                        }
                        if (equal) break cand;
                        pos = (pos + 1) & mask;
                    } else try g.insertGroup(a, p, b, i, hash, pos);
                    g.rows.items[idx].count += 1;
                    group_ids[i] = idx;
                }
            },
        }

        const gids = group_ids[0..n];
        for (g.sum_fields[0..g.sum_len]) |k| {
            for (gids, b.results[k][0..n]) |gid, val| {
                g.rows.items[gid].values[k] += val;
            }
        }
    }

    fn materializeCounts(g: *Groups) void {
        if (g.count_len == 0) return;
        for (g.rows.items) |*row| {
            const c: Cell = row.count;
            for (g.count_fields[0..g.count_len]) |k| row.values[k] = c;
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

    pub fn render(g: *Groups, a: A, db: *const cat.Catalog, p: *const Plan, q: *const parser.Query, out: *List(u8)) !void {
        g.materializeCounts();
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
