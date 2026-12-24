const std = @import("std");
const B = 32;
const initial: u64 = 0xcbf29ce484222325;
const invalid = error.InvalidTrace;

fn fold(h: u64, v: u64) u64 {
    return (h ^ v) *% 0x100000001b3;
}

const Key16 = extern struct { hi: u64, lo: u64 };

fn Tree(comptime Key: type) type {
    return struct {
        const Self = @This();
        const Page = extern struct {
            count: usize,
            next: usize,
            keys: [B]Key,
            values: [B]u64, // Child page IDs in branches.
        };

        pages: std.ArrayList(Page),
        root: usize = 0,
        height: usize = 0,
        free_head: usize = 0,
        cursor: usize = 1,

        fn init(a: std.mem.Allocator, limit: usize) !Self {
            var pages = try std.ArrayList(Page).initCapacity(a, limit / 15 + 18);
            pages.appendAssumeCapacity(std.mem.zeroes(Page)); // Null page ID.
            return .{ .pages = pages };
        }

        fn makeKey(rank: u64) Key {
            const suffix = rank * 0x9e3779b1;
            if (Key == u64) return (rank << 32) | (suffix & 0xffffffff);
            return .{ .hi = rank >> 8, .lo = ((rank & 255) << 56) | (suffix & 0x00ffffffffffffff) };
        }

        fn less(x: Key, y: Key) bool {
            if (Key == u64) return x < y;
            return x.hi < y.hi or (x.hi == y.hi and x.lo < y.lo);
        }

        fn eql(x: Key, y: Key) bool {
            if (Key == u64) return x == y;
            return x.hi == y.hi and x.lo == y.lo;
        }

        fn reset(t: *Self) void {
            t.cursor = 1;
            t.height = 0;
            t.free_head = 0;
            t.root = t.allocate();
        }

        fn allocate(t: *Self) usize {
            var p = t.free_head;
            if (p != 0) {
                t.free_head = t.pages.items[p].next;
            } else {
                p = t.cursor;
                t.cursor += 1;
                // Keep the high-water mark across the two builds.
                if (p == t.pages.items.len) t.pages.appendAssumeCapacity(std.mem.zeroes(Page));
            }
            t.pages.items[p].count = 0;
            t.pages.items[p].next = 0;
            return p;
        }

        fn recycle(t: *Self, p: usize) void {
            t.pages.items[p].next = t.free_head;
            t.free_head = p;
        }

        fn insertAt(page: *Page, i: usize, k: Key, v: u64) void {
            const n = page.count;
            std.mem.copyBackwards(Key, page.keys[i + 1 .. n + 1], page.keys[i..n]);
            std.mem.copyBackwards(u64, page.values[i + 1 .. n + 1], page.values[i..n]);
            page.keys[i] = k;
            page.values[i] = v;
            page.count += 1;
        }

        fn removeAt(page: *Page, i: usize) void {
            const n = page.count;
            std.mem.copyForwards(Key, page.keys[i .. n - 1], page.keys[i + 1 .. n]);
            std.mem.copyForwards(u64, page.values[i .. n - 1], page.values[i + 1 .. n]);
            page.count -= 1;
        }

        fn split(t: *Self, p: usize) usize {
            const r = t.allocate();
            const left = &t.pages.items[p];
            const right = &t.pages.items[r];
            @memcpy(right.keys[0 .. B / 2], left.keys[B / 2 ..]);
            @memcpy(right.values[0 .. B / 2], left.values[B / 2 ..]);
            left.count = B / 2;
            right.count = B / 2;
            right.next = left.next;
            left.next = r;
            return r;
        }

        fn btree_find(page: *const Page, k: Key, comptime branch: bool) usize {
            var lo: usize = 0;
            var hi = page.count;
            while (lo < hi) {
                const m = (lo + hi) / 2;
                const q = page.keys[m];
                if (if (branch) !less(k, q) else less(q, k)) {
                    lo = m + 1;
                } else {
                    hi = m;
                }
            }
            return if (branch and lo > 0) lo - 1 else lo;
        }

        fn leaf(t: *const Self, k: Key) usize {
            var p = t.root;
            for (0..t.height) |_| {
                const page = &t.pages.items[p];
                p = page.values[btree_find(page, k, true)];
            }
            return p;
        }

        fn get(t: *const Self, k: Key) u64 {
            const page = &t.pages.items[t.leaf(k)];
            const i = btree_find(page, k, false);
            return if (i < page.count and eql(page.keys[i], k)) page.values[i] else 0;
        }

        fn btree_put(t: *Self, k: Key, v: u64) u64 {
            if (t.pages.items[t.root].count == B) {
                const old = t.root;
                t.root = t.allocate();
                insertAt(&t.pages.items[t.root], 0, t.pages.items[old].keys[0], old);
                t.height += 1;
            }
            var p = t.root;
            for (0..t.height) |_| {
                // The pool was reserved up front, so a split never moves this page.
                const parent = &t.pages.items[p];
                const i = btree_find(parent, k, true);
                var child = parent.values[i];
                if (t.pages.items[child].count == B) {
                    const r = t.split(child);
                    const pivot = t.pages.items[r].keys[0];
                    insertAt(parent, i + 1, pivot, r);
                    if (!less(k, pivot)) child = r;
                }
                if (i == 0 and less(k, parent.keys[0])) parent.keys[0] = k;
                p = child;
            }
            const page = &t.pages.items[p];
            const i = btree_find(page, k, false);
            if (i < page.count and eql(page.keys[i], k)) {
                const old = page.values[i];
                page.values[i] = v;
                return old;
            }
            insertAt(page, i, k, v);
            return 0;
        }

        fn rebalance(t: *Self, parent: *Page, i: usize) void {
            const j = i -| 1;
            const left = &t.pages.items[parent.values[j]];
            const r = parent.values[j + 1];
            const right = &t.pages.items[r];
            if (left.count + right.count >= B) {
                if (i == 0) {
                    insertAt(left, left.count, right.keys[0], right.values[0]);
                    removeAt(right, 0);
                } else {
                    left.count -= 1;
                    insertAt(right, 0, left.keys[left.count], left.values[left.count]);
                }
                parent.keys[j + 1] = right.keys[0];
            } else {
                const first = left.count;
                const end = first + right.count;
                @memcpy(left.keys[first..end], right.keys[0..right.count]);
                @memcpy(left.values[first..end], right.values[0..right.count]);
                left.count = end;
                left.next = right.next;
                t.recycle(r);
                removeAt(parent, j + 1);
            }
            parent.keys[j] = left.keys[0];
        }

        fn erase(t: *Self, k: Key) u64 {
            var path: [8]usize = undefined;
            var slots: [8]usize = undefined;
            var p = t.root;
            for (0..t.height) |d| {
                const page = &t.pages.items[p];
                path[d] = p;
                slots[d] = btree_find(page, k, true);
                p = page.values[slots[d]];
            }
            var page = &t.pages.items[p];
            const i = btree_find(page, k, false);
            if (i == page.count or !eql(page.keys[i], k)) return 0;
            const old = page.values[i];
            removeAt(page, i);
            var depth = t.height;
            while (depth != 0) {
                depth -= 1;
                const parent = &t.pages.items[path[depth]];
                const pos = slots[depth];
                if (page.count < B / 2) {
                    t.rebalance(parent, pos);
                } else {
                    if (eql(parent.keys[pos], page.keys[0])) break;
                    parent.keys[pos] = page.keys[0];
                    if (pos != 0) break;
                }
                page = parent;
            }
            if (t.height != 0 and t.pages.items[t.root].count == 1) {
                const old_root = t.root;
                t.root = t.pages.items[old_root].values[0];
                t.recycle(old_root);
                t.height -= 1;
            }
            return old;
        }

        fn scan(t: *const Self, k: Key, limit: usize) u64 {
            var p = t.leaf(k);
            var i = btree_find(&t.pages.items[p], k, false);
            var left = limit;
            var h = initial;
            while (p != 0 and left != 0) {
                const page = &t.pages.items[p];
                while (i < page.count and left != 0) {
                    h = fold(h, page.values[i]);
                    i += 1;
                    left -= 1;
                }
                p = page.next;
                i = 0;
            }
            return h;
        }
    };
}

fn word(input: []const u8, i: usize) usize {
    return std.mem.readInt(u32, input[4 * i ..][0..4], .little);
}

fn replay(comptime Key: type, a: std.mem.Allocator, input: []const u8) !std.ArrayList(u8) {
    if (input.len < 24 or !std.mem.eql(u8, input[0..4], "BT32")) return invalid;
    const n = word(input, 1);
    const counts = [_]usize{ word(input, 2), word(input, 3), word(input, 4), word(input, 5) };
    if (n == 0 or n > 10_000_000 or counts[2] > 1_000_000 or
        input.len != 4 * (6 + n + counts[0] + counts[1] + counts[2] + counts[3])) return invalid;
    const limit = n + counts[2];
    const T = Tree(Key);
    var tree = try T.init(a, limit);
    defer tree.pages.deinit();
    const out = try a.alloc(u8, 56);
    errdefer a.free(out);
    for (0..2) |order| {
        tree.reset();
        for (0..n) |i| {
            const rank = if (order == 0) i else word(input, 6 + i);
            if (rank >= n or tree.btree_put(T.makeKey(rank), rank + 1) != 0) return invalid;
        }
        std.mem.writeInt(u64, out[order * 8 ..][0..8], tree.scan(T.makeKey(0), limit), .little);
    }
    var index = n;
    for (counts, 2..) |count, phase| {
        var h = initial;
        for (0..count) |_| {
            const op = word(input, 6 + index);
            const rank = op & 0x0fffffff;
            if (rank >= limit) return invalid;
            const k = T.makeKey(rank);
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
    std.mem.writeInt(u64, out[48..56], tree.scan(T.makeKey(0), limit), .little);
    return std.ArrayList(u8).fromOwnedSlice(a, out);
}

pub fn run(a: std.mem.Allocator, mode: []const u8, input: []const u8) !std.ArrayList(u8) {
    if (std.mem.eql(u8, mode, "u64")) return replay(u64, a, input);
    if (std.mem.eql(u8, mode, "key16")) return replay(Key16, a, input);
    return invalid;
}
