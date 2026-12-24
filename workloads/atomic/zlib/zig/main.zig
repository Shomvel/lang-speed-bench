const std = @import("std");
const Allocator = std.mem.Allocator;
const Invalid = error.InvalidGzip;

const Bits = struct {
    src: []const u8,
    pos: usize = 0,
    word: u64 = 0,
    have: u6 = 0,

    fn peek(b: *Bits, n: u6) usize {
        while (b.have < n and b.pos < b.src.len) {
            b.word |= @as(u64, b.src[b.pos]) << b.have;
            b.pos += 1;
            b.have += 8;
        }
        return b.word & ((@as(usize, 1) << n) - 1);
    }

    fn take(b: *Bits, n: u6) !usize {
        const v = b.peek(n);
        if (n > b.have) return Invalid;
        b.have -= n;
        b.word >>= n;
        return v;
    }
};

const Huff = struct {
    table: std.ArrayList(u32),

    fn init(a: Allocator) Huff {
        return .{ .table = std.ArrayList(u32).init(a) };
    }
    fn build(h: *Huff, lengths: []const u8, codes: bool) !void {
        var count = [_]usize{0} ** 16;
        var next = [_]usize{0} ** 16;
        var reverse: [288]usize = undefined;
        for (lengths) |n| {
            if (n > 0) count[n] += 1;
        }
        var space: usize = 1;
        for (1..16) |i| {
            next[i] = (next[i - 1] + count[i - 1]) * 2;
            if (count[i] > space * 2) return Invalid;
            space = space * 2 - count[i];
        }
        if (space != 0 and (codes or !(space == 32768 or (space == 16384 and count[1] == 1)))) return Invalid;
        try h.table.resize(512);
        @memset(h.table.items, 0);
        for (lengths, 0..) |n, s| {
            if (n == 0) continue;
            var c = next[n];
            next[n] += 1;
            var r: usize = 0;
            for (0..n) |_| {
                r = r * 2 + (c & 1);
                c >>= 1;
            }
            reverse[s] = r;
            if (n > 9) h.table.items[r & 511] = @max(h.table.items[r & 511], n - 9);
        }
        var end: u32 = 512;
        for (h.table.items) |*v| {
            const width = v.*;
            if (width == 0) continue;
            v.* = (end << 8) | (16 + width);
            end += @as(u32, 1) << @intCast(width);
        }
        try h.table.resize(end);
        @memset(h.table.items[512..], 0);
        for (lengths, 0..) |len, s| {
            if (len == 0) continue;
            var n: u6 = @intCast(len);
            var idx = reverse[s];
            var base: usize = 0;
            var size: usize = 512;
            if (n > 9) {
                const v = h.table.items[idx & 511];
                base = v >> 8;
                size = @as(usize, 1) << @intCast(v & 15);
                n -= 9;
                idx >>= 9;
            }
            while (idx < size) : (idx += @as(usize, 1) << n)
                h.table.items[base + idx] = @intCast((s << 8) | n);
        }
    }

    fn decode(h: *const Huff, b: *Bits) !usize {
        var v = h.table.items[b.peek(9)];
        if (v & 16 != 0) {
            _ = try b.take(9);
            v = h.table.items[(v >> 8) + b.peek(@intCast(v & 15))];
        }
        if (v == 0) return Invalid;
        _ = try b.take(@intCast(v & 15));
        return v >> 8;
    }
};

fn trees(a: Allocator, b: *Bits, kind: usize, lit: *Huff, dist: *Huff) !void {
    var lens = [_]u8{0} ** 320;
    var nl: usize = 288;
    var nd: usize = 32;
    if (kind == 1) {
        @memset(lens[0..144], 8);
        @memset(lens[144..256], 9);
        @memset(lens[256..280], 7);
        @memset(lens[280..288], 8);
        @memset(lens[288..], 5);
    } else {
        const order = [_]u8{ 16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15 };
        nl = try b.take(5) + 257;
        nd = try b.take(5) + 1;
        const nc = try b.take(4) + 4;
        if (nl > 286 or nd > 30) return Invalid;
        var cl = [_]u8{0} ** 19;
        for (0..nc) |i| cl[order[i]] = @intCast(try b.take(3));
        var code = Huff.init(a);
        defer code.table.deinit();
        try code.build(&cl, true);
        var i: usize = 0;
        while (i < nl + nd) {
            var v = try code.decode(b);
            var repeat: usize = 1;
            switch (v) {
                16 => {
                    if (i == 0) return Invalid;
                    repeat = try b.take(2) + 3;
                    v = lens[i - 1];
                },
                17 => {
                    repeat = try b.take(3) + 3;
                    v = 0;
                },
                18 => {
                    repeat = try b.take(7) + 11;
                    v = 0;
                },
                else => {},
            }
            if (i + repeat > nl + nd) return Invalid;
            @memset(lens[i .. i + repeat], @intCast(v));
            i += repeat;
        }
    }
    if (lens[256] == 0) return Invalid;
    try lit.build(lens[0..nl], false);
    try dist.build(lens[nl .. nl + nd], false);
}

fn inflateBlock(b: *Bits, lit: *const Huff, dist: *const Huff, out: []u8, pos: *usize) !void {
    const lengths = [_]usize{ 3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258 };
    const distances = [_]usize{ 1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577 };
    while (true) {
        const s = try lit.decode(b);
        if (s < 256) {
            if (pos.* == out.len) return Invalid;
            out[pos.*] = @intCast(s);
            pos.* += 1;
            continue;
        }
        if (s == 256) return;
        if (s > 285) return Invalid;
        const k = s - 257;
        const n = lengths[k] + try b.take(if (k < 8 or k == 28) 0 else @intCast(k / 4 - 1));
        const d = try dist.decode(b);
        if (d > 29) return Invalid;
        const back = distances[d] + try b.take(if (d < 4) 0 else @intCast(d / 2 - 1));
        if (back > pos.* or n > out.len - pos.*) return Invalid;
        for (0..n) |_| {
            out[pos.*] = out[pos.* - back];
            pos.* += 1;
        }
    }
}

fn crc32(input: []const u8) u32 {
    var table: [256]u32 = undefined;
    for (&table, 0..) |*slot, i| {
        var x: u32 = @intCast(i);
        for (0..8) |_| x = (x >> 1) ^ (if (x & 1 != 0) @as(u32, 0xedb88320) else 0);
        slot.* = x;
    }
    var crc: u32 = 0xffffffff;
    for (input) |c| crc = table[(crc ^ c) & 255] ^ (crc >> 8);
    return ~crc;
}

pub fn inflateGzip(a: Allocator, input: []const u8) ![]u8 {
    if (input.len < 18 or std.mem.readInt(u32, input[0..4], .little) != 0x00088b1f) return Invalid;
    const end = input.len - 8;
    const n = std.mem.readInt(u32, input[end + 4 ..][0..4], .little);
    if (n > 64 << 20) return Invalid;
    const out = try a.alloc(u8, n);
    errdefer a.free(out);
    @memset(out, 0);
    var b = Bits{ .src = input[10..end] };
    var lit = Huff.init(a);
    var dist = Huff.init(a);
    defer lit.table.deinit();
    defer dist.table.deinit();
    var pos: usize = 0;
    while (true) {
        const last = try b.take(1);
        const kind = try b.take(2);
        switch (kind) {
            0 => {
                _ = try b.take(b.have % 8);
                const count = try b.take(16);
                if ((count ^ try b.take(16)) != 65535 or count > n - pos) return Invalid;
                for (0..count) |_| {
                    out[pos] = @intCast(try b.take(8));
                    pos += 1;
                }
            },
            3 => return Invalid,
            else => {
                try trees(a, &b, kind, &lit, &dist);
                try inflateBlock(&b, &lit, &dist, out, &pos);
            },
        }
        if (last != 0) break;
    }
    if (b.pos != b.src.len or b.have >= 8 or pos != n or
        crc32(out) != std.mem.readInt(u32, input[end..][0..4], .little)) return Invalid;
    return out;
}

pub fn run(a: Allocator, mode: []const u8, input: []const u8) ![]u8 {
    if (!std.mem.eql(u8, mode, "inflate")) return Invalid;
    return inflateGzip(a, input);
}
