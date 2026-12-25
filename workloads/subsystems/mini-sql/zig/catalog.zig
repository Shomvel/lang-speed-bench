const std = @import("std");
const builtin = @import("builtin");
pub const A = std.mem.Allocator;
pub const Text = []const u8;
pub const List = std.ArrayListUnmanaged;
pub const Cell = i64;
pub const width = 1024;
pub const max_fields = 16;
pub const max_tables = 8;
pub const bad = error.InvalidSql;

pub const Reader = struct {
    data: Text,

    pub fn int(r: *Reader) !u32 {
        if (r.data.len < 4) return bad;
        const n = std.mem.readInt(u32, r.data[0..4], .little);
        r.data = r.data[4..];
        return n;
    }

    pub fn text(r: *Reader) !Text {
        const n = try r.int();
        if (n > r.data.len or n > 65536) return bad;
        const s = r.data[0..n];
        r.data = r.data[n..];
        return s;
    }
};

const Fence = struct { high: u32, begin: u32, count: u32 };
const BPlus = struct {
    rows: []u32 = &.{},
    nodes: List(Fence) = .{},
    leaves: u32 = 0,

    pub fn deinit(tree: *BPlus, a: A) void {
        a.free(tree.rows);
        tree.nodes.deinit(a);
    }

    // Bulk load a stable row-ID order. Each parent covers up to 32 high
    // fences; each packed leaf spans at most 64 contiguous entries.
    fn build(tree: *BPlus, a: A, values: []const u32, high: u32) !void {
        const low = std.mem.min(u32, values);
        if (high - low > 1000000) return bad;
        const offsets = try a.alloc(u32, high - low + 1);
        defer a.free(offsets);
        @memset(offsets, 0);
        for (values) |x| offsets[x - low] += 1;
        var sum: u32 = 0;
        for (offsets) |*n| {
            const next = sum + n.*;
            n.* = sum;
            sum = next;
        }
        tree.rows = try a.alloc(u32, values.len);
        for (values, 0..) |x, i| {
            const at = &offsets[x - low];
            tree.rows[at.*] = @intCast(i);
            at.* += 1;
        }
        var i: u32 = 0;
        while (i < values.len) : (i += 64) {
            const end: u32 = @intCast(@min(values.len, i + 64));
            try tree.nodes.append(a, .{ .high = values[tree.rows[end - 1]], .begin = i, .count = end - i });
        }
        tree.leaves = @intCast(tree.nodes.items.len);
        var first: u32 = 0;
        while (tree.nodes.items.len - first > 1) {
            i = first;
            const end: u32 = @intCast(tree.nodes.items.len);
            while (i < end) : (i += 32) {
                const after = @min(end, i + 32);
                const fence = tree.nodes.items[after - 1].high;
                try tree.nodes.append(a, .{ .high = fence, .begin = i, .count = after - i });
            }
            first = end;
        }
    }

    pub fn seek(tree: *const BPlus, values: []const u32, lower: Cell) usize {
        var at = tree.nodes.items.len - 1;
        if (tree.nodes.items[at].high < lower) return tree.rows.len;
        while (at >= tree.leaves) {
            at = tree.nodes.items[at].begin;
            while (tree.nodes.items[at].high < lower) at += 1;
        }
        var i = tree.nodes.items[at].begin;
        while (values[tree.rows[i]] < lower) i += 1;
        return i;
    }
};

const Table = struct { name: Text, count: u32 };
const Column = struct {
    name: Text,
    table: usize,
    kind: u32,
    high: u32 = 0,
    cells: []u32,
    index: BPlus = .{},

    fn deinit(col: *Column, a: A) void {
        a.free(col.cells);
        col.index.deinit(a);
    }
};

pub const Catalog = struct {
    dict: List(Text) = .{},
    tables: List(Table) = .{},
    columns: List(Column) = .{},

    pub fn deinit(db: *Catalog, a: A) void {
        for (db.columns.items) |*col| col.deinit(a);
        db.columns.deinit(a);
        db.tables.deinit(a);
        db.dict.deinit(a);
    }

    pub fn load(db: *Catalog, a: A, r: *Reader) !void {
        if (try r.int() != 0x314c5153) return bad;
        const nd = try r.int();
        if (nd > 100000) return bad;
        try db.dict.ensureTotalCapacityPrecise(a, nd);
        for (0..nd) |i| {
            const s = try r.text();
            if (i > 0 and std.mem.order(u8, db.dict.items[i - 1], s) != .lt) return bad;
            try db.dict.append(a, s);
        }
        const nt = try r.int();
        if (nt == 0 or nt > max_tables) return bad;
        for (0..nt) |table| {
            const name = try r.text();
            const rows = try r.int();
            const count = try r.int();
            if (name.len == 0 or rows == 0 or rows > 2000000 or count == 0 or count > 32 or db.columns.items.len + count > 64) return bad;
            for (db.tables.items) |prev| if (std.ascii.eqlIgnoreCase(prev.name, name)) return bad;
            try db.tables.append(a, .{ .name = name, .count = rows });
            for (0..count) |_| {
                const label = try r.text();
                const kind = try r.int();
                if (label.len == 0 or kind > 2 or r.data.len < rows * 4) return bad;
                for (db.columns.items) |prev| if (std.ascii.eqlIgnoreCase(prev.name, label)) return bad;
                var col = Column{ .name = label, .table = table, .kind = kind, .cells = try a.alloc(u32, rows) };
                errdefer col.deinit(a);
                const bytes = r.data[0 .. rows * 4];
                r.data = r.data[bytes.len..];
                if (comptime builtin.cpu.arch.endian() == .little) {
                    @memcpy(std.mem.sliceAsBytes(col.cells), bytes);
                } else {
                    for (col.cells, 0..) |*v, i| {
                        v.* = std.mem.readInt(u32, bytes[i * 4 ..][0..4], .little);
                    }
                }
                col.high = std.mem.max(u32, col.cells);
                if (kind == 1 and col.high >= nd) return bad;
                if (kind == 2) try col.index.build(a, col.cells, col.high);
                try db.columns.append(a, col);
            }
        }
    }

    pub fn tableId(db: *const Catalog, name: Text) !usize {
        for (db.tables.items, 0..) |row, i| if (std.ascii.eqlIgnoreCase(row.name, name)) return i;
        return bad;
    }
    pub fn colId(db: *const Catalog, name: Text) !usize {
        for (db.columns.items, 0..) |row, i| if (std.ascii.eqlIgnoreCase(row.name, name)) return i;
        return bad;
    }
};
