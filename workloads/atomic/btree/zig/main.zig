const std = @import("std");
const B = 32;
const initial: u64 = 0xcbf29ce484222325;
const invalid = error.InvalidTrace;

fn fold(h: u64, v: u64) u64 {
    return (h ^ v) *% 0x100000001b3;
}

const Key = struct {
    hi: u64,
    lo: u64,

    fn less(x: Key, y: Key) bool {
        return x.hi < y.hi or (x.hi == y.hi and x.lo < y.lo);
    }
    fn eql(x: Key, y: Key) bool {
        return x.hi == y.hi and x.lo == y.lo;
    }
};

const Tree = struct {
    width: usize,
    stride: usize,
    a: []u64,
    root: usize = 0,
    height: usize = 0,
    free_head: usize = 0,
    cursor: usize = 0,

    fn makeKey(t: *const Tree, rank: u64) Key {
        const suffix = rank * 0x9e3779b1;
        if (t.width == 1) return .{ .hi = (rank << 32) | (suffix & 0xffffffff), .lo = 0 };
        return .{ .hi = rank >> 8, .lo = ((rank & 255) << 56) | (suffix & 0x00ffffffffffffff) };
    }

    fn reset(t: *Tree) void {
        t.cursor = t.stride;
        t.height = 0;
        t.free_head = 0;
        t.root = t.allocate();
    }

    fn allocate(t: *Tree) usize {
        var p = t.free_head;
        if (p != 0) {
            t.free_head = t.a[p + 1];
        } else {
            p = t.cursor;
            t.cursor += t.stride;
        }
        t.a[p] = 0;
        t.a[p + 1] = 0;
        return p;
    }

    fn recycle(t: *Tree, p: usize) void {
        t.a[p + 1] = t.free_head;
        t.free_head = p;
    }

    fn key(t: *const Tree, p: usize, i: usize) Key {
        const k = p + 2 + t.width * i;
        return .{ .hi = t.a[k], .lo = if (t.width == 2) t.a[k + 1] else 0 };
    }

    fn setKey(t: *const Tree, p: usize, i: usize, k: Key) void {
        const at = p + 2 + t.width * i;
        t.a[at] = k.hi;
        if (t.width == 2) t.a[at + 1] = k.lo;
    }

    fn value(t: *const Tree, p: usize, i: usize) u64 {
        return t.a[p + t.stride - B + i];
    }

    fn copy(t: *const Tree, dst: usize, i: usize, src: usize, j: usize) void {
        t.setKey(dst, i, t.key(src, j));
        t.a[dst + t.stride - B + i] = t.value(src, j);
    }

    fn insertAt(t: *const Tree, p: usize, i: usize, k: Key, v: u64) void {
        var j: usize = t.a[p];
        while (j > i) : (j -= 1) t.copy(p, j, p, j - 1);
        t.setKey(p, i, k);
        t.a[p + t.stride - B + i] = v;
        t.a[p] += 1;
    }

    fn removeAt(t: *const Tree, p: usize, i: usize) void {
        t.a[p] -= 1;
        for (i..t.a[p]) |j| t.copy(p, j, p, j + 1);
    }

    fn split(t: *Tree, p: usize) usize {
        const r = t.allocate();
        for (0..B / 2) |j| t.copy(r, j, p, B / 2 + j);
        t.a[p] = B / 2;
        t.a[r] = B / 2;
        t.a[r + 1] = t.a[p + 1];
        t.a[p + 1] = r;
        return r;
    }

    fn btree_find(t: *const Tree, p: usize, k: Key, branch: bool) usize {
        var lo: usize = 0;
        var hi: usize = t.a[p];
        while (lo < hi) {
            const m = (lo + hi) / 2;
            const q = t.key(p, m);
            const advance = if (branch) !k.less(q) else q.less(k);
            if (advance) lo = m + 1 else hi = m;
        }
        return if (branch and lo > 0) lo - 1 else lo;
    }

    fn leaf(t: *const Tree, k: Key) usize {
        var p = t.root;
        for (0..t.height) |_| p = t.value(p, t.btree_find(p, k, true));
        return p;
    }

    fn get(t: *const Tree, k: Key) u64 {
        const p = t.leaf(k);
        const i = t.btree_find(p, k, false);
        return if (i < t.a[p] and t.key(p, i).eql(k)) t.value(p, i) else 0;
    }

    fn btree_put(t: *Tree, k: Key, v: u64) u64 {
        if (t.a[t.root] == B) {
            const old = t.root;
            t.root = t.allocate();
            t.insertAt(t.root, 0, t.key(old, 0), old);
            t.height += 1;
        }
        var p = t.root;
        for (0..t.height) |_| {
            const i = t.btree_find(p, k, true);
            var child: usize = t.value(p, i);
            if (t.a[child] == B) {
                const r = t.split(child);
                const pivot = t.key(r, 0);
                t.insertAt(p, i + 1, pivot, r);
                if (!k.less(pivot)) child = r;
            }
            if (i == 0 and k.less(t.key(p, 0))) t.setKey(p, 0, k);
            p = child;
        }
        const i = t.btree_find(p, k, false);
        if (i < t.a[p] and t.key(p, i).eql(k)) {
            const old = t.value(p, i);
            t.a[p + t.stride - B + i] = v;
            return old;
        }
        t.insertAt(p, i, k, v);
        return 0;
    }

    fn rebalance(t: *Tree, parent: usize, i: usize) void {
        const j = i -| 1;
        const l: usize = t.value(parent, j);
        const r: usize = t.value(parent, j + 1);
        if (t.a[l] + t.a[r] >= B) {
            if (i == 0) {
                t.insertAt(l, t.a[l], t.key(r, 0), t.value(r, 0));
                t.removeAt(r, 0);
            } else {
                t.a[l] -= 1;
                const last = t.a[l];
                t.insertAt(r, 0, t.key(l, last), t.value(l, last));
            }
            t.setKey(parent, j + 1, t.key(r, 0));
        } else {
            const first = t.a[l];
            for (0..t.a[r]) |s| t.copy(l, first + s, r, s);
            t.a[l] += t.a[r];
            t.a[l + 1] = t.a[r + 1];
            t.recycle(r);
            t.removeAt(parent, j + 1);
        }
        t.setKey(parent, j, t.key(l, 0));
    }

    fn erase(t: *Tree, k: Key) u64 {
        var path: [8]usize = undefined;
        var slots: [8]usize = undefined;
        var p = t.root;
        for (0..t.height) |d| {
            path[d] = p;
            slots[d] = t.btree_find(p, k, true);
            p = t.value(p, slots[d]);
        }
        const i = t.btree_find(p, k, false);
        if (i == t.a[p] or !t.key(p, i).eql(k)) return 0;
        const old = t.value(p, i);
        t.removeAt(p, i);
        var depth = t.height;
        while (depth != 0) {
            depth -= 1;
            const parent = path[depth];
            const pos = slots[depth];
            if (t.a[p] < B / 2) {
                t.rebalance(parent, pos);
            } else {
                if (t.key(parent, pos).eql(t.key(p, 0))) break;
                t.setKey(parent, pos, t.key(p, 0));
                if (pos != 0) break;
            }
            p = parent;
        }
        if (t.height != 0 and t.a[t.root] == 1) {
            const old_root = t.root;
            t.root = t.value(old_root, 0);
            t.recycle(old_root);
            t.height -= 1;
        }
        return old;
    }

    fn scan(t: *const Tree, k: Key, limit: usize) u64 {
        var p = t.leaf(k);
        var i = t.btree_find(p, k, false);
        var left = limit;
        var h = initial;
        while (p != 0 and left != 0) {
            while (i < t.a[p] and left != 0) {
                h = fold(h, t.value(p, i));
                i += 1;
                left -= 1;
            }
            p = t.a[p + 1];
            i = 0;
        }
        return h;
    }
};

fn word(input: []const u8, i: usize) usize {
    return std.mem.readInt(u32, input[4 * i ..][0..4], .little);
}

pub fn run(a: std.mem.Allocator, mode: []const u8, input: []const u8) ![]u8 {
    const width: usize = if (std.mem.eql(u8, mode, "u64")) 1 else if (std.mem.eql(u8, mode, "key16")) 2 else return invalid;
    if (input.len < 24 or !std.mem.eql(u8, input[0..4], "BT32")) return invalid;
    const n = word(input, 1);
    const counts = [_]usize{ word(input, 2), word(input, 3), word(input, 4), word(input, 5) };
    if (n == 0 or n > 10_000_000 or counts[2] > 1_000_000 or
        input.len != 4 * (6 + n + counts[0] + counts[1] + counts[2] + counts[3])) return invalid;
    const limit = n + counts[2];
    const stride = 2 + B * (width + 1);
    const pages = try a.alloc(u64, (limit / 15 + 18) * stride);
    defer a.free(pages);
    @memset(pages, 0);
    var tree = Tree{ .width = width, .stride = stride, .a = pages };
    const out = try a.alloc(u8, 56);
    errdefer a.free(out);
    for (0..2) |order| {
        tree.reset();
        for (0..n) |i| {
            const rank = if (order == 0) i else word(input, 6 + i);
            if (rank >= n or tree.btree_put(tree.makeKey(rank), rank + 1) != 0) return invalid;
        }
        std.mem.writeInt(u64, out[order * 8 ..][0..8], tree.scan(tree.makeKey(0), limit), .little);
    }
    var index = n;
    for (counts, 2..) |count, phase| {
        var h = initial;
        for (0..count) |_| {
            const op = word(input, 6 + index);
            const rank = op & 0x0fffffff;
            if (rank >= limit) return invalid;
            const k = tree.makeKey(rank);
            const prev = switch (op >> 28) {
                0 => tree.get(k),
                1 => tree.btree_put(k, ((index + 1) << 32) | (rank + 1)),
                2 => tree.scan(k, 100),
                3 => tree.erase(k),
                else => return invalid,
            };
            h = fold(h, prev);
            index += 1;
        }
        std.mem.writeInt(u64, out[phase * 8 ..][0..8], h, .little);
    }
    std.mem.writeInt(u64, out[48..56], tree.scan(tree.makeKey(0), limit), .little);
    return out;
}
