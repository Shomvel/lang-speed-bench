const std = @import("std");
const cat = @import("catalog.zig");
const parser = @import("syntax.zig");
const A = cat.A;
const Cell = cat.Cell;
const List = cat.List;
const bad = cat.bad;

pub const Filter = struct { column: usize, op: parser.Test, value: u32 = 0, part: cat.Text = "" };
pub const Scan = struct {
    table: usize = 0,
    first: usize = 0,
    after: usize = 0,
    index: ?usize = null,
    filters: List(Filter) = .{},
};
pub const Join = struct {
    table: usize,
    keys: usize,
    build: [2]usize = .{ 0, 0 },
    probe: [2]usize = .{ 0, 0 },
    slots: []u32 = &.{},
};
const Order = struct { field: usize, desc: bool };

pub const Plan = struct {
    base: usize = 0,
    used: [cat.max_tables]bool = @splat(false),
    scans: [cat.max_tables]Scan = @splat(.{}),
    joins: List(Join) = .{},
    keys: List(usize) = .{},
    order: List(Order) = .{},

    pub fn deinit(p: *Plan, a: A) void {
        for (&p.scans) |*s| s.filters.deinit(a);
        for (p.joins.items) |j| a.free(j.slots);
        p.joins.deinit(a);
        p.keys.deinit(a);
        p.order.deinit(a);
    }

    fn bindField(p: *const Plan, db: *const cat.Catalog, f: *parser.Field) !void {
        if (f.agg == .count) return;
        var bounds: [cat.max_fields]Cell = undefined;
        var top: usize = 0;
        for (f.expr.items) |*node| {
            if (node.op == .column or node.op == .literal) {
                if (top >= cat.max_fields) return bad;
                if (node.op == .literal) {
                    bounds[top] = @intCast(node.value);
                } else {
                    node.value = try db.colId(node.name);
                    const c = &db.columns.items[node.value];
                    if (!p.used[c.table]) return bad;
                    if (c.kind == 1) {
                        if (f.agg != .key or f.expr.items.len != 1) return bad;
                        f.text = true;
                    }
                    bounds[top] = c.high;
                }
                top += 1;
            } else {
                if (top < 2) return bad;
                top -= 1;
                const right = bounds[top];
                const left = &bounds[top - 1];
                if (node.op == .mul) {
                    left.* = std.math.mul(Cell, left.*, right) catch return bad;
                } else if (node.op != .quot) {
                    left.* = std.math.add(Cell, left.*, right) catch return bad;
                }
            }
        }
        const max: Cell = std.math.maxInt(Cell);
        if (top != 1 or (f.agg != .key and bounds[0] > @divTrunc(max, db.tables.items[p.base].count))) return bad;
    }

    pub fn bind(p: *Plan, a: A, db: *const cat.Catalog, q: *parser.Query) !void {
        p.base = try db.tableId(q.from);
        p.used[p.base] = true;
        for (db.tables.items, 0..) |table, id| {
            p.scans[id].table = id;
            p.scans[id].after = table.count;
        }
        for (q.joins.items) |link| {
            var j = Join{ .table = try db.tableId(link.name), .keys = link.keys };
            if (p.used[j.table]) return bad;
            for (0..link.keys) |k| {
                var x = try db.colId(link.left[k]);
                var y = try db.colId(link.right[k]);
                if (db.columns.items[y].table == j.table) std.mem.swap(usize, &x, &y);
                const left = &db.columns.items[x];
                const right = &db.columns.items[y];
                if (left.table != j.table or !p.used[right.table] or (left.kind == 1) != (right.kind == 1)) return bad;
                j.build[k] = x;
                j.probe[k] = y;
            }
            p.used[j.table] = true;
            try p.joins.append(a, j);
        }
        for (q.filters.items) |pred| {
            const id = try db.colId(pred.name);
            const c = &db.columns.items[id];
            if (!p.used[c.table] or (c.kind == 1) != (pred.literal != null)) return bad;
            const s = &p.scans[c.table];
            const op = pred.op;
            var value: Cell = pred.number;
            if (pred.literal) |text| {
                if (op == .contains) {
                    if (text.len < 2 or text[0] != '%' or text[text.len - 1] != '%') return bad;
                    const part = text[1 .. text.len - 1];
                    if (std.mem.indexOfAny(u8, part, "%_") != null) return bad;
                    try s.filters.append(a, .{ .column = id, .op = op, .part = part });
                    continue;
                }
                if (op != .eq) return bad;
                var lo: usize = 0;
                var hi: usize = db.dict.items.len;
                while (lo < hi) {
                    const mid = lo + (hi - lo) / 2;
                    if (std.mem.order(u8, db.dict.items[mid], text) == .lt) lo = mid + 1 else hi = mid;
                }
                value = if (lo < db.dict.items.len and std.mem.eql(u8, db.dict.items[lo], text))
                    @intCast(lo)
                else
                    @intCast(db.dict.items.len);
            } else if (op == .contains) return bad;
            if (c.kind == 2 and (s.index == null or s.index.? == id)) {
                s.index = id;
                if (op == .eq or op == .gt or op == .ge)
                    s.first = @max(s.first, c.index.seek(c.cells, value + @as(Cell, @intFromBool(op == .gt))));
                if (op == .eq or op == .lt or op == .le)
                    s.after = @min(s.after, c.index.seek(c.cells, value + @as(Cell, @intFromBool(op != .lt))));
            } else try s.filters.append(a, .{ .column = id, .op = op, .value = @intCast(value) });
        }
        for (q.fields.items) |*f| try p.bindField(db, f);
        var grouped = [_]bool{false} ** cat.max_fields;
        for (q.groups.items) |name| {
            const k = try q.fieldId(name);
            if (grouped[k] or q.fields.items[k].agg != .key) return bad;
            grouped[k] = true;
            try p.keys.append(a, k);
        }
        for (q.fields.items, 0..) |f, i| if (grouped[i] != (f.agg == .key)) return bad;
        for (q.order.items) |term| {
            const i = try q.fieldId(term.alias);
            if (q.fields.items[i].agg == .avg) return bad;
            try p.order.append(a, .{ .field = i, .desc = term.desc });
        }
    }
};
