const std = @import("std");
const Allocator = std.mem.Allocator;
const Invalid = error.InvalidGzip;

const Bits = struct {
    src: []const u8,
    pos: usize = 0,
    word: u64 = 0,
    have: u7 = 0,
    ok: bool = true,

    inline fn refill(b: *Bits) void {
        if (b.pos + 8 <= b.src.len) {
            const chunk = std.mem.readInt(u64, b.src[b.pos..][0..8], .little);
            b.word |= chunk << @intCast(b.have);
            b.pos += (63 - @as(usize, b.have)) >> 3;
            b.have |= 56;
        } else {
            while (b.have < 56 and b.pos < b.src.len) {
                b.word |= @as(u64, b.src[b.pos]) << @intCast(b.have);
                b.pos += 1;
                b.have += 8;
            }
        }
    }

    inline fn peekRaw(b: *const Bits, n: u6) usize {
        return @intCast(b.word & ((@as(u64, 1) << n) - 1));
    }

    inline fn dropRaw(b: *Bits, n: u6) void {
        if (n > b.have) {
            b.ok = false;
            b.have = 0;
            b.word = 0;
            return;
        }
        b.word >>= n;
        b.have -= n;
    }

    inline fn takeRaw(b: *Bits, n: u6) usize {
        const v = b.peekRaw(n);
        b.dropRaw(n);
        return v;
    }

    fn take(b: *Bits, n: u6) usize {
        if (b.have < n) b.refill();
        return b.takeRaw(n);
    }

    fn alignAndRewind(b: *Bits) void {
        const skip: u6 = @intCast(b.have & 7);
        b.word >>= skip;
        b.have -= skip;
        b.pos -= @as(usize, b.have >> 3);
        b.have = 0;
        b.word = 0;
    }

    fn rewind(b: *Bits) void {
        b.pos -= @as(usize, b.have >> 3);
        b.have &= 7;
    }
};

const Huff = struct {
    primary: [512]u32 = @splat(0),
    secondary: std.ArrayListUnmanaged(u32) = .{},

    fn deinit(h: *Huff, a: Allocator) void {
        h.secondary.deinit(a);
    }

    fn build(h: *Huff, a: Allocator, lengths: []const u8, codes: bool) !void {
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
        @memset(&h.primary, 0);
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
            if (n > 9) h.primary[r & 511] = @max(h.primary[r & 511], n - 9);
        }
        var end: u32 = 0;
        for (&h.primary) |*v| {
            const width = v.*;
            if (width == 0) continue;
            v.* = (end << 8) | (16 + width);
            end += @as(u32, 1) << @intCast(width);
        }
        h.secondary.clearRetainingCapacity();
        try h.secondary.resize(a, end);
        @memset(h.secondary.items, 0);
        for (lengths, 0..) |len, s| {
            if (len == 0) continue;
            var n: u6 = @intCast(len);
            var idx = reverse[s];
            if (n <= 9) {
                const entry: u32 = @intCast((s << 8) | n);
                while (idx < 512) : (idx += @as(usize, 1) << n)
                    h.primary[idx] = entry;
            } else {
                const v = h.primary[idx & 511];
                const base: usize = v >> 8;
                const width: u4 = @truncate(v);
                const size: usize = @as(usize, 1) << width;
                n -= 9;
                idx >>= 9;
                const entry: u32 = @intCast((s << 8) | n);
                while (idx < size) : (idx += @as(usize, 1) << n)
                    h.secondary.items[base + idx] = entry;
            }
        }
    }

    inline fn decode(h: *const Huff, b: *Bits) usize {
        const idx: u9 = @truncate(b.word);
        var v = h.primary[idx];
        if (v & 16 != 0) {
            b.dropRaw(9);
            const width: u4 = @truncate(v);
            v = h.secondary.items[(v >> 8) + b.peekRaw(width)];
        }
        if (v == 0) b.ok = false;
        const bits: u4 = @truncate(v);
        b.dropRaw(bits);
        return v >> 8;
    }
};

const Spec = struct {
    base: u16,
    extra: u6,
};

const lengths_table = [_]Spec{
    .{ .base = 3, .extra = 0 },   .{ .base = 4, .extra = 0 },   .{ .base = 5, .extra = 0 },
    .{ .base = 6, .extra = 0 },   .{ .base = 7, .extra = 0 },   .{ .base = 8, .extra = 0 },
    .{ .base = 9, .extra = 0 },   .{ .base = 10, .extra = 0 },  .{ .base = 11, .extra = 1 },
    .{ .base = 13, .extra = 1 },  .{ .base = 15, .extra = 1 },  .{ .base = 17, .extra = 1 },
    .{ .base = 19, .extra = 2 },  .{ .base = 23, .extra = 2 },  .{ .base = 27, .extra = 2 },
    .{ .base = 31, .extra = 2 },  .{ .base = 35, .extra = 3 },  .{ .base = 43, .extra = 3 },
    .{ .base = 51, .extra = 3 },  .{ .base = 59, .extra = 3 },  .{ .base = 67, .extra = 4 },
    .{ .base = 83, .extra = 4 },  .{ .base = 99, .extra = 4 },  .{ .base = 115, .extra = 4 },
    .{ .base = 131, .extra = 5 }, .{ .base = 163, .extra = 5 }, .{ .base = 195, .extra = 5 },
    .{ .base = 227, .extra = 5 }, .{ .base = 258, .extra = 0 },
};

const distances_table = [_]Spec{
    .{ .base = 1, .extra = 0 },      .{ .base = 2, .extra = 0 },      .{ .base = 3, .extra = 0 },
    .{ .base = 4, .extra = 0 },      .{ .base = 5, .extra = 1 },      .{ .base = 7, .extra = 1 },
    .{ .base = 9, .extra = 2 },      .{ .base = 13, .extra = 2 },     .{ .base = 17, .extra = 3 },
    .{ .base = 25, .extra = 3 },     .{ .base = 33, .extra = 4 },     .{ .base = 49, .extra = 4 },
    .{ .base = 65, .extra = 5 },     .{ .base = 97, .extra = 5 },     .{ .base = 129, .extra = 6 },
    .{ .base = 193, .extra = 6 },    .{ .base = 257, .extra = 7 },    .{ .base = 385, .extra = 7 },
    .{ .base = 513, .extra = 8 },    .{ .base = 769, .extra = 8 },    .{ .base = 1025, .extra = 9 },
    .{ .base = 1537, .extra = 9 },   .{ .base = 2049, .extra = 10 },  .{ .base = 3073, .extra = 10 },
    .{ .base = 4097, .extra = 11 },  .{ .base = 6145, .extra = 11 },  .{ .base = 8193, .extra = 12 },
    .{ .base = 12289, .extra = 12 }, .{ .base = 16385, .extra = 13 }, .{ .base = 24577, .extra = 13 },
};

const crc_table: [256]u32 = comptime blk: {
    @setEvalBranchQuota(4000);
    var table: [256]u32 = undefined;
    for (&table, 0..) |*slot, i| {
        var x: u32 = @intCast(i);
        for (0..8) |_| x = (x >> 1) ^ (if (x & 1 != 0) @as(u32, 0xedb88320) else 0);
        slot.* = x;
    }
    break :blk table;
};

fn trees(a: Allocator, b: *Bits, kind: usize, lit: *Huff, dist: *Huff, code: *Huff) !void {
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
        nl = b.take(5) + 257;
        nd = b.take(5) + 1;
        const nc = b.take(4) + 4;
        if (!b.ok or nl > 286 or nd > 30) return Invalid;
        var cl = [_]u8{0} ** 19;
        for (0..nc) |i| cl[order[i]] = @intCast(b.take(3));
        if (!b.ok) return Invalid;
        try code.build(a, &cl, true);
        var i: usize = 0;
        while (i < nl + nd) {
            b.refill();
            var v = code.decode(b);
            if (!b.ok) return Invalid;
            var repeat: usize = 1;
            switch (v) {
                16 => {
                    if (i == 0) return Invalid;
                    repeat = b.takeRaw(2) + 3;
                    v = lens[i - 1];
                },
                17 => {
                    repeat = b.takeRaw(3) + 3;
                    v = 0;
                },
                18 => {
                    repeat = b.takeRaw(7) + 11;
                    v = 0;
                },
                else => {},
            }
            if (!b.ok or i + repeat > nl + nd) return Invalid;
            @memset(lens[i .. i + repeat], @intCast(v));
            i += repeat;
        }
    }
    if (lens[256] == 0) return Invalid;
    try lit.build(a, lens[0..nl], false);
    try dist.build(a, lens[nl .. nl + nd], false);
}

fn inflateBlock(b: *Bits, lit: *const Huff, dist: *const Huff, out: []u8, start: usize) !usize {
    var pos = start;
    while (true) {
        b.refill();
        const s = lit.decode(b);
        if (!b.ok) return Invalid;
        if (s < 256) {
            if (pos >= out.len) return Invalid;
            out[pos] = @intCast(s);
            pos += 1;
            continue;
        }
        if (s == 256) return pos;
        if (s > 285) return Invalid;
        const len_spec = lengths_table[s - 257];
        const n = len_spec.base + b.takeRaw(len_spec.extra);
        const d = dist.decode(b);
        if (d > 29) return Invalid;
        const dist_spec = distances_table[d];
        const back = dist_spec.base + b.takeRaw(dist_spec.extra);
        if (!b.ok or back > pos or n > out.len - pos) return Invalid;
        if (back >= n) {
            @memcpy(out[pos..][0..n], out[pos - back ..][0..n]);
        } else if (back == 1) {
            @memset(out[pos..][0..n], out[pos - 1]);
        } else {
            var chunk = back;
            var written: usize = 0;
            while (written < n) {
                const step = @min(chunk, n - written);
                @memcpy(out[pos + written ..][0..step], out[pos - back ..][0..step]);
                written += step;
                chunk *= 2;
            }
        }
        pos += n;
    }
}

fn crc32(input: []const u8) u32 {
    var crc: u32 = 0xffffffff;
    for (input) |c| crc = crc_table[(crc ^ c) & 255] ^ (crc >> 8);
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
    var lit = Huff{};
    var dist = Huff{};
    var code = Huff{};
    defer lit.deinit(a);
    defer dist.deinit(a);
    defer code.deinit(a);
    var pos: usize = 0;
    while (true) {
        const last = b.take(1);
        const kind = b.take(2);
        if (!b.ok) return Invalid;
        switch (kind) {
            0 => {
                b.alignAndRewind();
                if (b.src.len - b.pos < 4) return Invalid;
                const count = std.mem.readInt(u16, b.src[b.pos..][0..2], .little);
                const ncount = std.mem.readInt(u16, b.src[b.pos + 2 ..][0..2], .little);
                b.pos += 4;
                if ((count ^ ncount) != 65535 or count > n - pos or count > b.src.len - b.pos) return Invalid;
                @memcpy(out[pos..][0..count], b.src[b.pos..][0..count]);
                b.pos += count;
                pos += count;
            },
            3 => return Invalid,
            else => {
                try trees(a, &b, kind, &lit, &dist, &code);
                pos = try inflateBlock(&b, &lit, &dist, out, pos);
            },
        }
        if (last != 0) break;
    }
    b.rewind();
    if (b.pos != b.src.len or pos != n or
        crc32(out) != std.mem.readInt(u32, input[end..][0..4], .little)) return Invalid;
    return out;
}

pub fn run(a: Allocator, mode: []const u8, input: []const u8) !std.ArrayList(u8) {
    if (!std.mem.eql(u8, mode, "inflate")) return Invalid;
    return std.ArrayList(u8).fromOwnedSlice(a, try inflateGzip(a, input));
}
