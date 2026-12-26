const std = @import("std");
const Allocator = std.mem.Allocator;
const Point = struct { x: i32, y: i32 };
const Color = [4]u8;

const Reader = struct {
    input: []const u8,
    pos: usize = 4,

    fn read(r: *Reader, comptime T: type) !T {
        const n = @sizeOf(T);
        if (r.pos + n > r.input.len) return error.Truncated;
        const value = std.mem.readInt(T, r.input[r.pos..][0..n], .little);
        r.pos += n;
        return value;
    }

    fn count(r: *Reader) !u32 {
        const n = try r.read(u32);
        if (n > 65535) return error.InvalidCount;
        return n;
    }

    fn point(r: *Reader, width: u32, height: u32) !Point {
        const x = try r.read(u16);
        const y = try r.read(u16);
        if (x > width * 16 or y > height * 16) return error.InvalidPoint;
        return .{ .x = x, .y = y };
    }
};

fn lerp(a: f32, b: f32, t: f32) f32 {
    return a + (b - a) * t;
}

fn cubic(a: f32, b: f32, c: f32, d: f32, t: f32) i32 {
    const ab = lerp(a, b, t);
    const bc = lerp(b, c, t);
    const cd = lerp(c, d, t);
    return @intFromFloat(lerp(lerp(ab, bc, t), lerp(bc, cd, t), t) + 0.5);
}

// Bit-exact floor((n + 127) / 255) for all n in 0..=65025.
fn div255(n: u32) u8 {
    const t = n + 128;
    return @intCast((t + (t >> 8)) >> 8);
}

const Edge = struct {
    x0: i32,
    y0: i32,
    dx: i32,
    dy: i32,
    end: u32,
    winding: i32,
    next: u32,
};

const Crossing = struct {
    x: u32,
    winding: i32,
};

const Canvas = struct {
    allocator: Allocator,
    width: u32,
    height: u32,
    heads: []u32,
    edges: std.ArrayListUnmanaged(Edge) = .{},
    active: std.ArrayListUnmanaged(u32) = .{},
    events: std.ArrayListUnmanaged(Crossing) = .{},
    coverage: []u8,
    first: u32 = 0,
    last: u32 = 0,
    left: u32 = 0,
    right: u32 = 0,

    fn init(allocator: Allocator, w: u32, h: u32) !Canvas {
        const heads = try allocator.alloc(u32, h * 4);
        errdefer allocator.free(heads);
        const coverage = try allocator.alloc(u8, w * 16);
        @memset(heads, 0);
        @memset(coverage, 0);
        return .{
            .allocator = allocator,
            .width = w,
            .height = h,
            .heads = heads,
            .coverage = coverage,
        };
    }

    fn deinit(s: *Canvas) void {
        s.allocator.free(s.heads);
        s.allocator.free(s.coverage);
        s.edges.deinit(s.allocator);
        s.active.deinit(s.allocator);
        s.events.deinit(s.allocator);
    }

    fn add(s: *Canvas, p: Point, q: Point) !void {
        const a = if (p.y < q.y) p else q;
        const b = if (p.y < q.y) q else p;
        const begin: u32 = @intCast(@divTrunc(a.y + 1, 4));
        const end: u32 = @intCast(@divTrunc(b.y + 1, 4));
        if (begin == end) return;
        s.first = @min(s.first, begin);
        s.last = @max(s.last, end);
        try s.edges.append(s.allocator, .{
            .x0 = a.x,
            .y0 = a.y,
            .dx = b.x - a.x,
            .dy = b.y - a.y,
            .end = end,
            .winding = if (p.y < q.y) 1 else -1,
            .next = s.heads[begin],
        });
        s.heads[begin] = @intCast(s.edges.items.len);
    }

    fn subdivide(s: *Canvas, a: Point, b: Point, c: Point, d: Point) !void {
        const ax: f32 = @floatFromInt(a.x);
        const bx: f32 = @floatFromInt(b.x);
        const cx: f32 = @floatFromInt(c.x);
        const dx: f32 = @floatFromInt(d.x);
        const ay: f32 = @floatFromInt(a.y);
        const by: f32 = @floatFromInt(b.y);
        const cy: f32 = @floatFromInt(c.y);
        const dy: f32 = @floatFromInt(d.y);
        var p = a;
        for (1..9) |step| {
            const t = @as(f32, @floatFromInt(step)) * 0.125;
            const q = Point{
                .x = cubic(ax, bx, cx, dx, t),
                .y = cubic(ay, by, cy, dy, t),
            };
            try s.add(p, q);
            p = q;
        }
    }

    fn path(s: *Canvas, r: *Reader, count: u32) !void {
        s.edges.clearRetainingCapacity();
        s.first = s.height * 4;
        s.last = 0;
        const start = try r.point(s.width, s.height);
        var p = start;
        for (0..count) |_| {
            switch (try r.read(u8)) {
                1 => {
                    const d = try r.point(s.width, s.height);
                    try s.add(p, d);
                    p = d;
                },
                3 => {
                    const b = try r.point(s.width, s.height);
                    const c = try r.point(s.width, s.height);
                    const d = try r.point(s.width, s.height);
                    try s.subdivide(p, b, c, d);
                    p = d;
                },
                else => return error.InvalidSegment,
            }
        }
        if (p.x != start.x or p.y != start.y) return error.OpenPath;
    }

    fn crossings(s: *Canvas, y: u32) !void {
        var link = s.heads[y];
        s.heads[y] = 0;
        while (link != 0) {
            try s.active.append(s.allocator, link - 1);
            link = s.edges.items[link - 1].next;
        }
        s.events.clearRetainingCapacity();
        try s.events.ensureTotalCapacity(s.allocator, s.active.items.len);
        const sy: i32 = @intCast(y * 4 + 2);
        var keep: usize = 0;
        for (s.active.items) |id| {
            const e = &s.edges.items[id];
            if (y >= e.end) continue;
            s.active.items[keep] = id;
            keep += 1;
            const num = (e.x0 + 2) * e.dy + (sy - e.y0) * e.dx;
            const hit = Crossing{
                .x = @as(u32, @intCast(num)) / (@as(u32, @intCast(e.dy)) * 4),
                .winding = e.winding,
            };
            var j = s.events.items.len;
            s.events.appendAssumeCapacity(hit);
            while (j > 0 and s.events.items[j - 1].x > hit.x) : (j -= 1) {
                s.events.items[j] = s.events.items[j - 1];
            }
            s.events.items[j] = hit;
        }
        s.active.shrinkRetainingCapacity(keep);
    }

    fn span(s: *Canvas, y: u32, begin: u32, end: u32) void {
        s.left = @min(s.left, begin / 64);
        s.right = @max(s.right, (end + 63) / 64);
        const ty_off: usize = (y % 16) * 16;
        const px0 = begin / 4;
        const rem0 = begin % 4;
        const px1 = end / 4;
        const rem1 = end % 4;
        if (px0 == px1) {
            const idx = (px0 / 16) * 256 + ty_off + (px0 % 16);
            s.coverage[idx] += @intCast(end - begin);
            return;
        }
        var px = px0;
        if (rem0 != 0) {
            const idx = (px0 / 16) * 256 + ty_off + (px0 % 16);
            s.coverage[idx] += @intCast(4 - rem0);
            px = px0 + 1;
        }
        while (px < px1) {
            const tile: usize = px / 16;
            const tx: usize = px % 16;
            const span_len: usize = @min(px1 - px, 16 - tx);
            const base = tile * 256 + ty_off + tx;
            for (s.coverage[base .. base + span_len]) |*c| c.* += 4;
            px += @intCast(span_len);
        }
        if (rem1 != 0) {
            const idx = (px1 / 16) * 256 + ty_off + (px1 % 16);
            s.coverage[idx] += @intCast(rem1);
        }
    }

    fn over(src: u32, dst: u32, alpha: u32) u8 {
        return div255(src * alpha + dst * (255 - alpha));
    }

    fn blend_tiles_impl(s: *Canvas, comptime opaque_src: bool, band: u32, color: Color, frame: []u8) void {
        for (s.left..s.right) |tile| {
            for (0..16) |y| {
                const base = tile * 256 + y * 16;
                const samples = s.coverage[base..][0..16];
                if (std.mem.allEqual(u8, samples, 0)) continue;
                const row = ((band * 16 + y) * s.width + tile * 16) * 4;
                const pixels = frame[row..][0..64];
                for (samples, 0..) |*sample, x| {
                    const hits = sample.*;
                    if (hits == 0) continue;
                    sample.* = 0;
                    const pixel = pixels[x * 4 ..][0..4];
                    if (opaque_src and hits == 16) {
                        pixel[0] = color[0];
                        pixel[1] = color[1];
                        pixel[2] = color[2];
                        pixel[3] = 255;
                        continue;
                    }
                    const alpha = (@as(u32, color[3]) * hits + 8) / 16;
                    pixel[0] = over(color[0], pixel[0], alpha);
                    pixel[1] = over(color[1], pixel[1], alpha);
                    pixel[2] = over(color[2], pixel[2], alpha);
                    pixel[3] = over(255, pixel[3], alpha);
                }
            }
        }
    }

    fn blend_tiles(s: *Canvas, band: u32, color: Color, frame: []u8) void {
        if (s.left >= s.right) return;
        if (color[3] == 255) {
            s.blend_tiles_impl(true, band, color, frame);
        } else {
            s.blend_tiles_impl(false, band, color, frame);
        }
    }

    fn rasterize(s: *Canvas, color: Color, frame: []u8) !void {
        if (s.first >= s.last) return;
        s.active.clearRetainingCapacity();
        s.left = s.width / 16;
        s.right = 0;
        var y = s.first;
        while (y < s.last) : (y += 1) {
            try s.crossings(y);
            var prev: u32 = 0;
            var winding: i32 = 0;
            for (s.events.items) |hit| {
                if (winding != 0 and prev < hit.x) s.span(y / 4, prev, hit.x);
                winding += hit.winding;
                prev = hit.x;
            }
            if (y % 64 == 63 or y + 1 == s.last) {
                s.blend_tiles(y / 64, color, frame);
                s.left = s.width / 16;
                s.right = 0;
            }
        }
    }
};

pub fn run(a: Allocator, mode: []const u8, input: []const u8) !std.ArrayList(u8) {
    if (!std.mem.eql(u8, mode, "fill") or !std.mem.startsWith(u8, input, "R2D1"))
        return error.InvalidHeader;
    var r = Reader{ .input = input };
    const w: u32 = try r.read(u16);
    const h: u32 = try r.read(u16);
    const n = try r.count();
    if (w == 0 or h == 0 or w > 1024 or h > 1024 or w % 16 != 0 or h % 16 != 0)
        return error.InvalidDimensions;
    var canvas = try Canvas.init(a, w, h);
    defer canvas.deinit();
    const frame = try a.alloc(u8, w * h * 4);
    errdefer a.free(frame);
    @memset(frame, 0);
    for (0..n) |_| {
        if (r.pos + 4 > input.len) return error.Truncated;
        const color = input[r.pos..][0..4].*;
        r.pos += 4;
        const count = try r.count();
        try canvas.path(&r, count);
        try canvas.rasterize(color, frame);
    }
    if (r.pos != input.len) return error.TrailingData;
    return std.ArrayList(u8).fromOwnedSlice(a, frame);
}
