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

pub fn sql_scan(db: *const Catalog, s: *const plan.Scan, start: usize, b: *Batch) void {
    b.n = @min(cat.width, s.after - start);
    const rows = &b.rows[s.table];
    for (0..b.n) |i| {
        b.active[i] = @intCast(i);
        rows[i] = if (s.index) |idx| db.columns.items[idx].index.rows[start + i] else @intCast(start + i);
    }
    for (s.filters.items) |f| {
        const c = &db.columns.items[f.column];
        var keep: usize = 0;
        for (b.active[0..b.n]) |lane| {
            const x = c.cells[rows[lane]];
            const selected = switch (f.op) {
                .lt => x < f.value,
                .le => x <= f.value,
                .gt => x > f.value,
                .ge => x >= f.value,
                .eq => x == f.value,
                .contains => std.mem.indexOf(u8, db.dict.items[x], f.part) != null,
            };
            if (selected) {
                b.active[keep] = lane;
                keep += 1;
            }
        }
        b.n = keep;
    }
}

fn locate(db: *const Catalog, j: *const plan.Join, x: u32, z: u32) usize {
    const h = if (j.keys == 1) x else hashNext(x, z);
    const mask = j.slots.len - 1;
    var pos = bucket(h, mask);
    while (j.slots[pos] != 0) {
        const row = j.slots[pos] - 1;
        if (db.columns.items[j.build[0]].cells[row] == x and
            (j.keys == 1 or db.columns.items[j.build[1]].cells[row] == z)) break;
        pos = (pos + 1) & mask;
    }
    return pos;
}

pub fn sql_build(a: cat.A, db: *const Catalog, s: *const plan.Scan, j: *plan.Join, b: *Batch) !void {
    var capacity: usize = 2;
    while (capacity < 2 * db.tables.items[s.table].count) capacity *= 2;
    j.slots = try a.alloc(u32, capacity);
    @memset(j.slots, 0);
    var start = s.first;
    while (start < s.after) : (start += cat.width) {
        sql_scan(db, s, start, b);
        for (b.active[0..b.n]) |lane| {
            const row = b.rows[s.table][lane];
            const x = db.columns.items[j.build[0]].cells[row];
            const z = if (j.keys == 1) 0 else db.columns.items[j.build[1]].cells[row];
            const pos = locate(db, j, x, z);
            if (j.slots[pos] != 0) return bad;
            j.slots[pos] = row + 1;
        }
    }
}

pub fn sql_probe(db: *const Catalog, j: *const plan.Join, b: *Batch) void {
    var keep: usize = 0;
    const left = &db.columns.items[j.probe[0]];
    const right = &db.columns.items[j.probe[1]];
    for (b.active[0..b.n]) |lane| {
        const x = left.cells[b.rows[left.table][lane]];
        const z = if (j.keys == 1) 0 else right.cells[b.rows[right.table][lane]];
        const found = j.slots[locate(db, j, x, z)];
        if (found != 0) {
            b.rows[j.table][lane] = found - 1;
            b.active[keep] = lane;
            keep += 1;
        }
    }
    b.n = keep;
}

// Process one opcode over a dense vector of surviving lanes.
pub fn sql_evaluate(db: *const Catalog, f: *const parser.Field, index: usize, b: *Batch) !void {
    if (f.agg == .count) return;
    var top: usize = 0;
    for (f.expr.items) |op| {
        switch (op.op) {
            .column => {
                const c = &db.columns.items[op.value];
                for (b.active[0..b.n], 0..) |lane, i| b.stack[top][i] = c.cells[b.rows[c.table][lane]];
                top += 1;
            },
            .literal => {
                @memset(b.stack[top][0..b.n], @intCast(op.value));
                top += 1;
            },
            else => {
                top -= 1;
                const right = b.stack[top][0..b.n];
                const left = b.stack[top - 1][0..b.n];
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
    @memcpy(b.results[index][0..b.n], b.stack[0][0..b.n]);
}
