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
    head: []u32,
    vals: []i8,
    phase: []u8,
    level: []u32,
    reason: []u32,
    stamp: []u32,
    position: []u32,
    score: []u32,
    heap: Words = .{},
    trail: Words = .{},
    limits: Words = .{},
    learned: Words = .{},

    fn init(a: Allocator, n: u32, clauses: u32) !Solver {
        const head = try a.alloc(u32, 2 * @as(usize, n));
        errdefer a.free(head);
        const vals = try a.alloc(i8, 2 * @as(usize, n));
        errdefer a.free(vals);
        const phase = try a.alloc(u8, n);
        errdefer a.free(phase);
        const level = try a.alloc(u32, n);
        errdefer a.free(level);
        const reason = try a.alloc(u32, n);
        errdefer a.free(reason);
        const stamp = try a.alloc(u32, n);
        errdefer a.free(stamp);
        const position = try a.alloc(u32, n);
        errdefer a.free(position);
        const score = try a.alloc(u32, n);
        errdefer a.free(score);

        @memset(head, 0);
        @memset(vals, 0);
        @memset(phase, 0);
        @memset(level, 0);
        @memset(reason, 0);
        @memset(stamp, 0);
        @memset(score, 0);

        var arena: Words = .{};
        errdefer arena.deinit(a);
        try arena.ensureTotalCapacity(a, @as(usize, clauses) * 6 + 64);
        arena.appendAssumeCapacity(0);

        var heap: Words = .{};
        errdefer heap.deinit(a);
        try heap.ensureTotalCapacity(a, n);

        var trail: Words = .{};
        errdefer trail.deinit(a);
        try trail.ensureTotalCapacity(a, n);

        var limits: Words = .{};
        errdefer limits.deinit(a);
        try limits.ensureTotalCapacity(a, n);

        var learned: Words = .{};
        errdefer learned.deinit(a);
        try learned.ensureTotalCapacity(a, n);

        for (0..n) |v| {
            heap.appendAssumeCapacity(@intCast(v));
            position[v] = @intCast(v);
        }

        return .{
            .a = a,
            .arena = arena,
            .head = head,
            .vals = vals,
            .phase = phase,
            .level = level,
            .reason = reason,
            .stamp = stamp,
            .position = position,
            .score = score,
            .heap = heap,
            .trail = trail,
            .limits = limits,
            .learned = learned,
        };
    }

    fn deinit(s: *Solver) void {
        s.a.free(s.head);
        s.a.free(s.vals);
        s.a.free(s.phase);
        s.a.free(s.level);
        s.a.free(s.reason);
        s.a.free(s.stamp);
        s.a.free(s.position);
        s.a.free(s.score);
        s.arena.deinit(s.a);
        s.heap.deinit(s.a);
        s.trail.deinit(s.a);
        s.limits.deinit(s.a);
        s.learned.deinit(s.a);
    }

    inline fn key(s: *const Solver, v: u32) u64 {
        return (@as(u64, s.score[v]) << 32) | @as(u64, ~v);
    }

    inline fn put(s: *Solver, i: u32, v: u32) void {
        s.heap.items[i] = v;
        s.position[v] = i;
    }

    fn up(s: *Solver, start: u32, v: u32) void {
        const vk = s.key(v);
        var i = start;
        while (i != 0) {
            const p = (i - 1) / 2;
            const pv = s.heap.items[p];
            if (vk <= s.key(pv)) break;
            s.put(i, pv);
            i = p;
        }
        s.put(i, v);
    }

    fn down(s: *Solver, start: u32, v: u32) void {
        const vk = s.key(v);
        const items = s.heap.items;
        const n = items.len;
        var i: usize = start;
        while (i * 2 + 1 < n) {
            var j = i * 2 + 1;
            var child = items[j];
            var ck = s.key(child);
            if (j + 1 < n) {
                const right = items[j + 1];
                const rk = s.key(right);
                if (rk > ck) {
                    j += 1;
                    child = right;
                    ck = rk;
                }
            }
            if (ck <= vk) break;
            s.put(@intCast(i), child);
            i = j;
        }
        s.put(@intCast(i), v);
    }

    fn decide(s: *Solver) ?u32 {
        while (s.heap.items.len != 0) {
            const v = s.heap.items[0];
            const last = s.heap.pop().?;
            s.position[v] = none;
            if (s.heap.items.len != 0) s.down(0, last);
            if (s.vals[2 * v] == 0) return 2 * v + s.phase[v];
        }
        return null;
    }

    fn assign(s: *Solver, lit: u32, cause: u32) void {
        s.vals[lit] = 1;
        s.vals[lit ^ 1] = -1;
        const v = lit / 2;
        s.phase[v] = @intCast(lit & 1);
        s.level[v] = @intCast(s.limits.items.len);
        s.reason[v] = cause;
        s.trail.appendAssumeCapacity(lit);
    }

    fn rewindTo(s: *Solver, depth: u32) void {
        if (s.limits.items.len <= depth) return;
        const target = s.limits.items[depth];
        while (s.trail.items.len > target) {
            const lit = s.trail.pop().?;
            s.vals[lit] = 0;
            s.vals[lit ^ 1] = 0;
            const v = lit / 2;
            if (s.position[v] == none) {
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
            s.arena.items[off + 1 + slot] = s.head[lit];
            s.head[lit] = @intCast(2 * off + slot);
        }
    }

    fn appendClause(s: *Solver) !u32 {
        const off: u32 = @intCast(s.arena.items.len);
        try s.arena.appendSlice(s.a, &.{ @intCast(s.learned.items.len), 0, 0 });
        try s.arena.appendSlice(s.a, s.learned.items);
        if (s.learned.items.len >= 2) s.attach(off);
        return off;
    }

    fn propagate(s: *Solver) u32 {
        const words = s.arena.items;
        const head = s.head;
        const vals = s.vals;
        while (s.cursor < s.trail.items.len) {
            const lit = s.trail.items[s.cursor] ^ 1;
            s.cursor += 1;
            var watch = head[lit];
            var prev: u32 = 0;
            while (watch != 0) {
                const off = watch / 2;
                const slot = watch & 1;
                const link = off + 1 + slot;
                const next = words[link];
                const base = off + 3;
                const other = words[base + (1 - slot)];
                const other_val = vals[other];
                if (other_val != 1) {
                    const length = words[off];
                    if (length > 2) {
                        const rest = words[base + 2 .. base + length];
                        var rel: usize = 0;
                        while (rel < rest.len and vals[rest[rel]] == -1) : (rel += 1) {}
                        if (rel < rest.len) {
                            const fresh = rest[rel];
                            words[base + slot] = fresh;
                            rest[rel] = lit;
                            if (prev != 0) words[prev] = next else head[lit] = next;
                            words[link] = head[fresh];
                            head[fresh] = watch;
                            watch = next;
                            continue;
                        }
                    }
                    if (other_val == -1) return off;
                    s.assign(other, off);
                }
                prev = link;
                watch = next;
            }
        }
        return 0;
    }

    fn analyze(s: *Solver, conflict: u32) !void {
        s.conflicts += 1;
        const cur_conflict = s.conflicts;
        const cur_level: u32 = @intCast(s.limits.items.len);
        s.learned.clearRetainingCapacity();
        s.learned.appendAssumeCapacity(0);
        var count: u32 = 0;
        var idx = s.trail.items.len;
        var back: u32 = 0;
        var off = conflict;
        const pivot = while (true) {
            const len = s.arena.items[off];
            for (s.arena.items[off + 3 .. off + 3 + len]) |lit| {
                const v = lit / 2;
                const lvl = s.level[v];
                if (lvl == 0 or s.stamp[v] == cur_conflict) continue;
                s.stamp[v] = cur_conflict;
                s.score[v] += 65536;
                if (s.position[v] != none) s.up(s.position[v], v);
                if (lvl == cur_level) {
                    count += 1;
                } else {
                    s.learned.appendAssumeCapacity(lit);
                    if (lvl > back) {
                        back = lvl;
                        std.mem.swap(u32, &s.learned.items[1], &s.learned.items[s.learned.items.len - 1]);
                    }
                }
            }
            idx -= 1;
            while (s.stamp[s.trail.items[idx] / 2] != cur_conflict) idx -= 1;
            count -= 1;
            if (count == 0) break s.trail.items[idx];
            off = s.reason[s.trail.items[idx] / 2];
        };
        s.learned.items[0] = pivot ^ 1;
        s.rewindTo(back);
        const why = try s.appendClause();
        s.assign(s.learned.items[0], why);
        if (cur_conflict % 32 == 0) {
            for (s.score) |*x| x.* >>= 1;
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
                if (dst != src) {
                    std.mem.copyForwards(u32, s.arena.items[dst .. dst + size], s.arena.items[src .. src + size]);
                }
                dst += size;
            }
            src += size;
        }
        s.arena.shrinkRetainingCapacity(dst);
        @memset(s.head, 0);
        var p: u32 = 1;
        while (p < dst) : (p += s.arena.items[p] + 3) {
            if (s.arena.items[p] >= 2) s.attach(p);
        }
        s.cursor = 0;
    }

    fn solve(s: *Solver) !bool {
        if (s.contradiction) return false;
        while (true) {
            const why = s.propagate();
            if (why != 0) {
                if (s.limits.items.len == 0) return false;
                try s.analyze(why);
                if (s.conflicts % 128 == 0) s.restart();
            } else {
                const lit = s.decide() orelse return true;
                s.limits.appendAssumeCapacity(@intCast(s.trail.items.len));
                s.assign(lit, 0);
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
            const c = r.data[r.pos];
            if (c == 'c') {
                r.pos += 1;
                while (r.pos < r.data.len) {
                    const ch = r.data[r.pos];
                    r.pos += 1;
                    if (ch == '\n') break;
                }
            } else if (c == ' ' or c == '\n' or c == '\r' or c == '\t') {
                r.pos += 1;
            } else break;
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
    var s = try Solver.init(a, vars, clauses);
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
            s.learned.appendAssumeCapacity(2 * (x - 1) + @as(u32, @intFromBool(neg)));
        }
        switch (s.learned.items.len) {
            0 => s.contradiction = true,
            1 => {
                const lit = s.learned.items[0];
                const v = s.vals[lit];
                if (v == -1) s.contradiction = true;
                if (v == 0) s.assign(lit, 0);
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
    for (0..vars) |v| out[4 + v] = if (s.vals[2 * v] == 1) '1' else '0';
    out[vars + 4] = '\n';
    return std.ArrayList(u8).fromOwnedSlice(a, out);
}
