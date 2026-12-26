const std = @import("std");
const cat = @import("catalog.zig");
const parser = @import("syntax.zig");
const plan = @import("plan.zig");
const Catalog = cat.Catalog;
const Cell = cat.Cell;
const bad = cat.bad;

pub const Batch = struct {
    n: usize,
    active: [cat.width]u32,
    rows: [cat.max_tables][cat.width]u32,
    stack: [cat.max_fields][cat.width]Cell,
    results: [cat.max_fields][cat.width]Cell,
};

pub fn hashNext(h: u32, x: u32) u32 {
    return (h *% 65599) ^ x;
}
pub fn bucket(hash: u32, mask: usize) usize {
    const h = hash *% 2654435761;
    return (h ^ (h >> 16)) & mask;
}

fn filterNumeric(comptime op: parser.Test, cells: []const u32, rows: []const u32, active: []u32, n: usize, val: u32) usize {
    var keep: usize = 0;
    for (active[0..n]) |lane| {
        const x = cells[rows[lane]];
        const selected = switch (op) {
            .lt => x < val,
            .le => x <= val,
            .gt => x > val,
            .ge => x >= val,
            .eq => x == val,
            .contains => unreachable,
        };
        if (selected) {
            active[keep] = lane;
            keep += 1;
        }
    }
    return keep;
}

pub fn sql_scan(db: *const Catalog, s: *const plan.Scan, start: usize, b: *Batch) void {
    const n = @min(cat.width, s.after - start);
    b.n = n;
    const rows = &b.rows[s.table];
    for (0..n) |i| b.active[i] = @intCast(i);
    if (s.index) |idx| {
        @memcpy(rows[0..n], db.columns.items[idx].index.rows[start .. start + n]);
    } else {
        for (0..n) |i| rows[i] = @intCast(start + i);
    }
    for (s.filters.items) |f| {
        if (b.n == 0) break;
        const cells = db.columns.items[f.column].cells;
        switch (f.op) {
            .lt => b.n = filterNumeric(.lt, cells, rows, &b.active, b.n, f.value),
            .le => b.n = filterNumeric(.le, cells, rows, &b.active, b.n, f.value),
            .gt => b.n = filterNumeric(.gt, cells, rows, &b.active, b.n, f.value),
            .ge => b.n = filterNumeric(.ge, cells, rows, &b.active, b.n, f.value),
            .eq => b.n = filterNumeric(.eq, cells, rows, &b.active, b.n, f.value),
            .contains => {
                const dict = db.dict.items;
                var keep: usize = 0;
                for (b.active[0..b.n]) |lane| {
                    if (std.mem.indexOf(u8, dict[cells[rows[lane]]], f.part) != null) {
                        b.active[keep] = lane;
                        keep += 1;
                    }
                }
                b.n = keep;
            },
        }
    }
}

fn buildKeys(comptime arity: usize, db: *const Catalog, s: *const plan.Scan, j: *plan.Join, b: *Batch) !void {
    const slots = j.slots;
    const mask = slots.len - 1;
    const b0 = db.columns.items[j.build[0]].cells;
    const b1 = if (arity == 2) db.columns.items[j.build[1]].cells else b0;
    var start = s.first;
    while (start < s.after) : (start += cat.width) {
        sql_scan(db, s, start, b);
        const trows = &b.rows[s.table];
        for (b.active[0..b.n]) |lane| {
            const row = trows[lane];
            const x = b0[row];
            const z = if (arity == 2) b1[row] else 0;
            const h = if (arity == 1) x else hashNext(x, z);
            var pos = bucket(h, mask);
            while (slots[pos] != 0) {
                const prev = slots[pos] - 1;
                if (b0[prev] == x and (arity == 1 or b1[prev] == z)) return bad;
                pos = (pos + 1) & mask;
            }
            slots[pos] = row + 1;
        }
    }
}

pub fn sql_build(a: cat.A, db: *const Catalog, s: *const plan.Scan, j: *plan.Join, b: *Batch) !void {
    var capacity: usize = 2;
    while (capacity < 2 * db.tables.items[s.table].count) capacity *= 2;
    j.slots = try a.alloc(u32, capacity);
    @memset(j.slots, 0);
    if (j.keys == 1) {
        try buildKeys(1, db, s, j, b);
    } else {
        try buildKeys(2, db, s, j, b);
    }
}

fn probeKeys(comptime arity: usize, db: *const Catalog, j: *const plan.Join, b: *Batch) void {
    const slots = j.slots;
    if (slots.len == 0) {
        b.n = 0;
        return;
    }
    const mask = slots.len - 1;
    const left = &db.columns.items[j.probe[0]];
    const p0 = left.cells;
    const p0_rows = &b.rows[left.table];
    const b0 = db.columns.items[j.build[0]].cells;
    const right = if (arity == 2) &db.columns.items[j.probe[1]] else left;
    const p1 = if (arity == 2) right.cells else p0;
    const p1_rows = if (arity == 2) &b.rows[right.table] else p0_rows;
    const b1 = if (arity == 2) db.columns.items[j.build[1]].cells else b0;
    const dst_rows = &b.rows[j.table];
    var keep: usize = 0;
    for (b.active[0..b.n]) |lane| {
        const x = p0[p0_rows[lane]];
        const z = if (arity == 2) p1[p1_rows[lane]] else 0;
        const h = if (arity == 1) x else hashNext(x, z);
        var pos = bucket(h, mask);
        var found: u32 = 0;
        while (slots[pos] != 0) {
            const slot = slots[pos];
            const row = slot - 1;
            if (b0[row] == x and (arity == 1 or b1[row] == z)) {
                found = slot;
                break;
            }
            pos = (pos + 1) & mask;
        }
        if (found != 0) {
            dst_rows[lane] = found - 1;
            b.active[keep] = lane;
            keep += 1;
        }
    }
    b.n = keep;
}

pub fn sql_probe(db: *const Catalog, j: *const plan.Join, b: *Batch) void {
    if (j.keys == 1) {
        probeKeys(1, db, j, b);
    } else {
        probeKeys(2, db, j, b);
    }
}

// Process one opcode over a dense vector of surviving lanes.
pub fn sql_evaluate(db: *const Catalog, f: *const parser.Field, index: usize, b: *Batch) !void {
    if (f.agg == .count) return;
    const n = b.n;
    const out = b.results[index][0..n];
    if (f.expr.items.len == 1) {
        const op = f.expr.items[0];
        switch (op.op) {
            .column => {
                const c = &db.columns.items[op.value];
                const cells = c.cells;
                const trows = &b.rows[c.table];
                for (b.active[0..n], out) |lane, *dst| dst.* = cells[trows[lane]];
                return;
            },
            .literal => {
                @memset(out, @intCast(op.value));
                return;
            },
            else => return bad,
        }
    }
    const last = f.expr.items.len - 1;
    var top: usize = 0;
    for (f.expr.items[0..last]) |op| {
        switch (op.op) {
            .column => {
                const c = &db.columns.items[op.value];
                const cells = c.cells;
                const trows = &b.rows[c.table];
                const dst_slice = b.stack[top][0..n];
                for (b.active[0..n], dst_slice) |lane, *dst| dst.* = cells[trows[lane]];
                top += 1;
            },
            .literal => {
                @memset(b.stack[top][0..n], @intCast(op.value));
                top += 1;
            },
            else => {
                top -= 1;
                const right = b.stack[top][0..n];
                const left = b.stack[top - 1][0..n];
                switch (op.op) {
                    .add => {
                        for (left, right) |*x, y| x.* += y;
                    },
                    .sub => {
                        for (left, right) |*x, y| x.* -= y;
                    },
                    .mul => {
                        for (left, right) |*x, y| x.* *= y;
                    },
                    .quot => {
                        for (left, right) |*x, y| {
                            if (y == 0) return bad;
                            x.* = @divTrunc(x.*, y);
                        }
                    },
                    else => return bad,
                }
            },
        }
    }
    if (top != 2) return bad;
    const left = b.stack[0][0..n];
    const right = b.stack[1][0..n];
    switch (f.expr.items[last].op) {
        .add => {
            for (out, left, right) |*dst, x, y| dst.* = x + y;
        },
        .sub => {
            for (out, left, right) |*dst, x, y| dst.* = x - y;
        },
        .mul => {
            for (out, left, right) |*dst, x, y| dst.* = x * y;
        },
        .quot => {
            for (out, left, right) |*dst, x, y| {
                if (y == 0) return bad;
                dst.* = @divTrunc(x, y);
            }
        },
        else => return bad,
    }
}
