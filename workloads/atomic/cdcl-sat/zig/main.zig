const std = @import("std");
const Words = std.ArrayListUnmanaged(u32);
const none = std.math.maxInt(u32);
const Allocator = std.mem.Allocator;

const Solver = struct {
    a: Allocator,
    cursor: u32 = 0,
    conflicts: u32 = 0,
    originals: u32 = 0,
    recent: u32 = 0,
    contradiction: bool = false,
    arena: Words = .{},
    head: Words = .{},
    value: Words = .{},
    level: Words = .{},
    reason: Words = .{},
    stamp: Words = .{},
    phase: Words = .{},
    heap: Words = .{},
    position: Words = .{},
    score: Words = .{},
    trail: Words = .{},
    limits: Words = .{},
    learned: Words = .{},

    fn init(a: Allocator, n: u32) !Solver {
        var s = Solver{ .a = a };
        errdefer s.deinit();
        try s.arena.append(a, 0);
        try s.head.appendNTimes(a, 0, 2 * n);
        inline for (.{ &s.value, &s.level, &s.reason, &s.stamp, &s.phase, &s.heap, &s.position, &s.score }) |w| {
            try w.appendNTimes(a, 0, n);
        }
        for (0..n) |v| {
            s.heap.items[v] = @intCast(v);
            s.position.items[v] = @intCast(v);
        }
        return s;
    }

    fn deinit(s: *Solver) void {
        inline for (std.meta.fields(Solver)) |field| {
            if (field.type == Words) @field(s, field.name).deinit(s.a);
        }
    }

    fn higher(s: *const Solver, a: u32, b: u32) bool {
        return s.score.items[a] > s.score.items[b] or
            (s.score.items[a] == s.score.items[b] and a < b);
    }

    fn put(s: *Solver, i: u32, v: u32) void {
        s.heap.items[i] = v;
        s.position.items[v] = i;
    }

    fn up(s: *Solver, start: u32, v: u32) void {
        var i = start;
        while (i != 0 and s.higher(v, s.heap.items[(i - 1) / 2])) {
            s.put(i, s.heap.items[(i - 1) / 2]);
            i = (i - 1) / 2;
        }
        s.put(i, v);
    }

    fn down(s: *Solver, start: u32, v: u32) void {
        var i = start;
        while (i * 2 + 1 < s.heap.items.len) {
            var j = i * 2 + 1;
            if (j + 1 < s.heap.items.len and s.higher(s.heap.items[j + 1], s.heap.items[j])) j += 1;
            if (!s.higher(s.heap.items[j], v)) break;
            s.put(i, s.heap.items[j]);
            i = j;
        }
        s.put(i, v);
    }

    fn decide(s: *Solver) ?u32 {
        while (s.heap.items.len != 0) {
            const v = s.heap.items[0];
            const last = s.heap.pop().?;
            s.position.items[v] = none;
            if (s.heap.items.len != 0) s.down(0, last);
            if (s.value.items[v] == 0) return 2 * v + s.phase.items[v];
        }
        return null;
    }

    fn state(s: *const Solver, lit: u32) u32 {
        const x = s.value.items[lit / 2];
        return if (x == 0) 0 else if (x == 1 + (lit & 1)) 1 else 2;
    }

    fn assign(s: *Solver, lit: u32, cause: u32) !void {
        const v = lit / 2;
        s.value.items[v] = 1 + (lit & 1);
        s.phase.items[v] = lit & 1;
        s.level.items[v] = @intCast(s.limits.items.len);
        s.reason.items[v] = cause;
        try s.trail.append(s.a, lit);
    }

    fn rewindTo(s: *Solver, depth: u32) void {
        if (s.limits.items.len <= depth) return;
        while (s.trail.items.len > s.limits.items[depth]) {
            const v = s.trail.pop().? / 2;
            s.value.items[v] = 0;
            if (s.position.items[v] == none) {
                // The initial heap has room for all variables.
                s.heap.appendAssumeCapacity(v);
                s.up(@intCast(s.heap.items.len - 1), v);
            }
        }
        s.cursor = @intCast(s.trail.items.len);
        s.limits.shrinkRetainingCapacity(depth);
    }

    fn attach(s: *Solver, off: u32) void {
        for (0..2) |slot| {
            const lit = s.arena.items[off + 3 + slot];
            s.arena.items[off + 1 + slot] = s.head.items[lit];
            s.head.items[lit] = @intCast(2 * off + slot);
        }
    }

    fn appendClause(s: *Solver) !u32 {
        const off: u32 = @intCast(s.arena.items.len);
        try s.arena.appendSlice(s.a, &.{ @intCast(s.learned.items.len), 0, 0 });
        try s.arena.appendSlice(s.a, s.learned.items);
        if (s.learned.items.len >= 2) s.attach(off);
        return off;
    }

    fn propagate(s: *Solver) !u32 {
        const words = s.arena.items;
        while (s.cursor < s.trail.items.len) {
            const lit = s.trail.items[s.cursor] ^ 1;
            s.cursor += 1;
            var watch = s.head.items[lit];
            var prev: u32 = 0;
            while (watch != 0) {
                const off = watch / 2;
                const slot = watch & 1;
                const link = off + 1 + slot;
                const next = words[link];
                const base = off + 3;
                const other = words[base + (1 - slot)];
                if (s.state(other) != 1) {
                    var k: u32 = 2;
                    const length = words[off];
                    while (k < length and s.state(words[base + k]) == 2) k += 1;
                    if (k < length) {
                        const fresh = words[base + k];
                        words[base + slot] = fresh;
                        words[base + k] = lit;
                        if (prev != 0) words[prev] = next else s.head.items[lit] = next;
                        words[link] = s.head.items[fresh];
                        s.head.items[fresh] = watch;
                        watch = next;
                        continue;
                    }
                    if (s.state(other) == 2) return off;
                    try s.assign(other, off);
                }
                prev = link;
                watch = next;
            }
        }
        return 0;
    }

    fn analyze(s: *Solver, conflict: u32) !void {
        s.conflicts += 1;
        s.learned.clearRetainingCapacity();
        try s.learned.append(s.a, 0);
        var count: u32 = 0;
        var idx = s.trail.items.len;
        var back: u32 = 0;
        var off = conflict;
        const pivot = while (true) {
            for (0..s.arena.items[off]) |j| {
                const lit = s.arena.items[off + 3 + j];
                const v = lit / 2;
                if (s.level.items[v] == 0 or s.stamp.items[v] == s.conflicts) continue;
                s.stamp.items[v] = s.conflicts;
                s.score.items[v] += 65536;
                if (s.position.items[v] != none) s.up(s.position.items[v], v);
                if (s.level.items[v] == s.limits.items.len) {
                    count += 1;
                } else {
                    try s.learned.append(s.a, lit);
                    if (s.level.items[v] > back) {
                        back = s.level.items[v];
                        std.mem.swap(u32, &s.learned.items[1], &s.learned.items[s.learned.items.len - 1]);
                    }
                }
            }
            idx -= 1;
            while (s.stamp.items[s.trail.items[idx] / 2] != s.conflicts) idx -= 1;
            count -= 1;
            if (count == 0) break s.trail.items[idx];
            off = s.reason.items[s.trail.items[idx] / 2];
        };
        s.learned.items[0] = pivot ^ 1;
        s.rewindTo(back);
        const why = try s.appendClause();
        try s.assign(s.learned.items[0], why);
        if (s.conflicts % 32 == 0) {
            for (s.score.items) |*x| x.* >>= 1;
            var i = s.heap.items.len / 2;
            while (i > 0) {
                i -= 1;
                s.down(@intCast(i), s.heap.items[i]);
            }
        }
    }

    fn restart(s: *Solver) void {
        s.rewindTo(0);
        if (s.conflicts % 512 == 384) s.recent = @intCast(s.arena.items.len);
        if (s.conflicts % 512 != 0) return;
        var dst = s.originals;
        var src = dst;
        while (src < s.arena.items.len) {
            const size = s.arena.items[src] + 3;
            if (size <= 6 or src >= s.recent) {
                for (0..size) |j| {
                    s.arena.items[dst] = s.arena.items[src + j];
                    dst += 1;
                }
            }
            src += size;
        }
        s.arena.shrinkRetainingCapacity(dst);
        @memset(s.head.items, 0);
        var p: u32 = 1;
        while (p < dst) : (p += s.arena.items[p] + 3) {
            if (s.arena.items[p] >= 2) s.attach(p);
        }
        s.cursor = 0;
    }

    fn solve(s: *Solver) !bool {
        if (s.contradiction) return false;
        while (true) {
            const why = try s.propagate();
            if (why != 0) {
                if (s.limits.items.len == 0) return false;
                try s.analyze(why);
                if (s.conflicts % 128 == 0) s.restart();
            } else {
                const lit = s.decide() orelse return true;
                try s.limits.append(s.a, @intCast(s.trail.items.len));
                try s.assign(lit, 0);
            }
        }
    }
};

const Reader = struct {
    data: []const u8,
    pos: usize = 0,

    fn next(r: *Reader, b: u8) bool {
        if (r.pos == r.data.len or r.data[r.pos] != b) return false;
        r.pos += 1;
        return true;
    }

    fn skip(r: *Reader) void {
        while (r.pos < r.data.len) {
            if (r.next('c')) {
                while (r.pos < r.data.len and !r.next('\n')) r.pos += 1;
            } else if (!r.next(' ') and !r.next('\n') and !r.next('\r') and !r.next('\t')) break;
        }
    }

    fn number(r: *Reader) !u32 {
        var x: u32 = 0;
        const start = r.pos;
        while (r.pos < r.data.len and std.ascii.isDigit(r.data[r.pos])) : (r.pos += 1) {
            x = 10 * x + r.data[r.pos] - '0';
            if (x > 1000000) return error.BadInput;
        }
        if (r.pos == start or (r.pos < r.data.len and r.data[r.pos] > ' ')) return error.BadInput;
        return x;
    }
};

pub fn run(a: Allocator, mode: []const u8, input: []const u8) !std.ArrayList(u8) {
    if (!std.mem.eql(u8, mode, "solve")) return error.BadInput;
    var r = Reader{ .data = input };
    r.skip();
    for ("p cnf ") |b| if (!r.next(b)) return error.BadInput;
    const vars = try r.number();
    if (vars == 0) return error.BadInput;
    r.skip();
    const clauses = try r.number();
    var s = try Solver.init(a, vars);
    defer s.deinit();
    const seen = try a.alloc(u32, vars);
    defer a.free(seen);
    @memset(seen, 0);
    var i: u32 = 1;
    while (i <= clauses) : (i += 1) {
        s.learned.clearRetainingCapacity();
        while (true) {
            r.skip();
            const neg = r.next('-');
            const x = try r.number();
            if (x > vars or (neg and x == 0)) return error.BadInput;
            if (x == 0) break;
            if (seen[x - 1] == i) return error.BadInput;
            seen[x - 1] = i;
            try s.learned.append(a, 2 * (x - 1) + @as(u32, @intFromBool(neg)));
        }
        switch (s.learned.items.len) {
            0 => s.contradiction = true,
            1 => {
                const lit = s.learned.items[0];
                if (s.state(lit) == 2) s.contradiction = true;
                if (s.state(lit) == 0) try s.assign(lit, 0);
            },
            else => _ = try s.appendClause(),
        }
    }
    r.skip();
    if (r.pos != input.len) return error.BadInput;
    s.originals = @intCast(s.arena.items.len);
    if (!try s.solve()) return std.ArrayList(u8).fromOwnedSlice(a, try a.dupe(u8, "UNSAT\n"));
    const out = try a.alloc(u8, vars + 5);
    @memcpy(out[0..4], "SAT\n");
    for (s.value.items, 4..) |x, j| out[j] = if (x == 1) '1' else '0';
    out[vars + 4] = '\n';
    return std.ArrayList(u8).fromOwnedSlice(a, out);
}
