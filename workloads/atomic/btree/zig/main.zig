const std = @import("std");
const B = 32;
const initial: u64 = 0xcbf29ce484222325;
const invalid = error.InvalidTrace;

inline fn fold(h: u64, v: u64) u64 {
    return (h ^ v) *% 0x100000001b3;
}

fn Tree(comptime Key: type) type {
    return struct {
        const Self = @This();

        const BranchPage = struct {
            keys: [B]Key align(64),
            children: [B]u32,
            count: u32,
        };

        const LeafPage = struct {
            keys: [B]Key align(64),
            values: [B]u64,
            count: u32,
            next: u32,
        };

        leaves: std.ArrayList(LeafPage),
        branches: std.ArrayList(BranchPage),
        root: u32 = 0,
        height: usize = 0,
        leaf_free: u32 = 0,
        leaf_cursor: u32 = 1,
        branch_free: u32 = 0,
        branch_cursor: u32 = 1,

        fn init(a: std.mem.Allocator, limit: usize) !Self {
            var leaves = try std.ArrayList(LeafPage).initCapacity(a, limit / 16 + 10);
            errdefer leaves.deinit();
            const null_leaf = leaves.addOneAssumeCapacity();
            null_leaf.count = 0;
            null_leaf.next = 0;

            var branches = try std.ArrayList(BranchPage).initCapacity(a, limit / 224 + 18);
            errdefer branches.deinit();
            const null_branch = branches.addOneAssumeCapacity();
            null_branch.count = 0;

            return .{ .leaves = leaves, .branches = branches };
        }

        fn deinit(t: *Self) void {
            t.leaves.deinit();
            t.branches.deinit();
        }

        inline fn makeKey(rank: u64) Key {
            const suffix = rank *% 0x9e3779b1;
            if (Key == u64) return (rank << 32) | (suffix & 0xffffffff);
            const hi: u128 = rank >> 8;
            const lo: u128 = ((rank & 255) << 56) | (suffix & 0x00ffffffffffffff);
            return (hi << 64) | lo;
        }

        fn reset(t: *Self) void {
            t.leaf_cursor = 1;
            t.branch_cursor = 1;
            t.leaf_free = 0;
            t.branch_free = 0;
            t.height = 0;
            t.root = t.allocateLeaf();
        }

        fn allocateLeaf(t: *Self) u32 {
            var p = t.leaf_free;
            if (p != 0) {
                t.leaf_free = t.leaves.items[p].next;
            } else {
                p = t.leaf_cursor;
                t.leaf_cursor += 1;
                if (p == t.leaves.items.len) {
                    _ = t.leaves.addOneAssumeCapacity();
                }
            }
            const page = &t.leaves.items[p];
            page.count = 0;
            page.next = 0;
            return p;
        }

        inline fn recycleLeaf(t: *Self, p: u32) void {
            t.leaves.items[p].next = t.leaf_free;
            t.leaf_free = p;
        }

        fn allocateBranch(t: *Self) u32 {
            var p = t.branch_free;
            if (p != 0) {
                t.branch_free = t.branches.items[p].children[0];
            } else {
                p = t.branch_cursor;
                t.branch_cursor += 1;
                if (p == t.branches.items.len) {
                    _ = t.branches.addOneAssumeCapacity();
                }
            }
            t.branches.items[p].count = 0;
            return p;
        }

        inline fn recycleBranch(t: *Self, p: u32) void {
            t.branches.items[p].children[0] = t.branch_free;
            t.branch_free = p;
        }

        inline fn insertBranchAt(page: *BranchPage, i: usize, k: Key, child: u32) void {
            const n: usize = page.count;
            std.mem.copyBackwards(Key, page.keys[i + 1 .. n + 1], page.keys[i..n]);
            std.mem.copyBackwards(u32, page.children[i + 1 .. n + 1], page.children[i..n]);
            page.keys[i] = k;
            page.children[i] = child;
            page.count = @intCast(n + 1);
        }

        inline fn removeBranchAt(page: *BranchPage, i: usize) void {
            const n: usize = page.count;
            std.mem.copyForwards(Key, page.keys[i .. n - 1], page.keys[i + 1 .. n]);
            std.mem.copyForwards(u32, page.children[i .. n - 1], page.children[i + 1 .. n]);
            page.count = @intCast(n - 1);
        }

        inline fn insertLeafAt(page: *LeafPage, i: usize, k: Key, v: u64) void {
            const n: usize = page.count;
            std.mem.copyBackwards(Key, page.keys[i + 1 .. n + 1], page.keys[i..n]);
            std.mem.copyBackwards(u64, page.values[i + 1 .. n + 1], page.values[i..n]);
            page.keys[i] = k;
            page.values[i] = v;
            page.count = @intCast(n + 1);
        }

        inline fn removeLeafAt(page: *LeafPage, i: usize) void {
            const n: usize = page.count;
            std.mem.copyForwards(Key, page.keys[i .. n - 1], page.keys[i + 1 .. n]);
            std.mem.copyForwards(u64, page.values[i .. n - 1], page.values[i + 1 .. n]);
            page.count = @intCast(n - 1);
        }

        fn splitLeaf(t: *Self, p: u32) u32 {
            @branchHint(.cold);
            const r = t.allocateLeaf();
            const left = &t.leaves.items[p];
            const right = &t.leaves.items[r];
            @memcpy(right.keys[0 .. B / 2], left.keys[B / 2 ..]);
            @memcpy(right.values[0 .. B / 2], left.values[B / 2 ..]);
            left.count = B / 2;
            right.count = B / 2;
            right.next = left.next;
            left.next = r;
            return r;
        }

        fn splitBranch(t: *Self, p: u32) u32 {
            @branchHint(.cold);
            const r = t.allocateBranch();
            const left = &t.branches.items[p];
            const right = &t.branches.items[r];
            @memcpy(right.keys[0 .. B / 2], left.keys[B / 2 ..]);
            @memcpy(right.children[0 .. B / 2], left.children[B / 2 ..]);
            left.count = B / 2;
            right.count = B / 2;
            return r;
        }

        inline fn findBranch(page: *const BranchPage, k: Key) usize {
            const keys = page.keys[0..page.count];
            var lo: usize = 0;
            var hi: usize = keys.len;
            while (lo < hi) {
                const m = (lo + hi) >> 1;
                if (keys[m] <= k) {
                    lo = m + 1;
                } else {
                    hi = m;
                }
            }
            return lo -| 1;
        }

        inline fn findLeaf(page: *const LeafPage, k: Key) usize {
            const keys = page.keys[0..page.count];
            var lo: usize = 0;
            var hi: usize = keys.len;
            while (lo < hi) {
                const m = (lo + hi) >> 1;
                if (keys[m] < k) {
                    lo = m + 1;
                } else {
                    hi = m;
                }
            }
            return lo;
        }

        inline fn leaf(t: *const Self, k: Key) u32 {
            var p = t.root;
            for (0..t.height) |_| {
                const page = &t.branches.items[p];
                p = page.children[findBranch(page, k)];
            }
            return p;
        }

        fn get(t: *const Self, k: Key) u64 {
            const page = &t.leaves.items[t.leaf(k)];
            const i = findLeaf(page, k);
            return if (i < page.count and page.keys[i] == k) page.values[i] else 0;
        }

        fn btree_put(t: *Self, k: Key, v: u64) u64 {
            if (t.height == 0) {
                if (t.leaves.items[t.root].count == B) {
                    const old = t.root;
                    const first = t.leaves.items[old].keys[0];
                    const new_root = t.allocateBranch();
                    const b = &t.branches.items[new_root];
                    b.keys[0] = first;
                    b.children[0] = old;
                    b.count = 1;
                    t.root = new_root;
                    t.height = 1;
                }
            } else if (t.branches.items[t.root].count == B) {
                const old = t.root;
                const first = t.branches.items[old].keys[0];
                const new_root = t.allocateBranch();
                const b = &t.branches.items[new_root];
                b.keys[0] = first;
                b.children[0] = old;
                b.count = 1;
                t.root = new_root;
                t.height += 1;
            }

            var p = t.root;
            if (t.height > 0) {
                for (1..t.height) |_| {
                    const parent = &t.branches.items[p];
                    const i = findBranch(parent, k);
                    if (i == 0 and k < parent.keys[0]) parent.keys[0] = k;
                    var child = parent.children[i];
                    if (t.branches.items[child].count == B) {
                        const r = t.splitBranch(child);
                        const pivot = t.branches.items[r].keys[0];
                        insertBranchAt(parent, i + 1, pivot, r);
                        if (k >= pivot) child = r;
                    }
                    p = child;
                }
                const parent = &t.branches.items[p];
                const i = findBranch(parent, k);
                if (i == 0 and k < parent.keys[0]) parent.keys[0] = k;
                var child = parent.children[i];
                if (t.leaves.items[child].count == B) {
                    const r = t.splitLeaf(child);
                    const pivot = t.leaves.items[r].keys[0];
                    insertBranchAt(parent, i + 1, pivot, r);
                    if (k >= pivot) child = r;
                }
                p = child;
            }

            const page = &t.leaves.items[p];
            const i = findLeaf(page, k);
            if (i < page.count and page.keys[i] == k) {
                const old = page.values[i];
                page.values[i] = v;
                return old;
            }
            insertLeafAt(page, i, k, v);
            return 0;
        }

        fn rebalanceLeaf(t: *Self, parent: *BranchPage, i: usize) void {
            const j = i -| 1;
            const left = &t.leaves.items[parent.children[j]];
            const r = parent.children[j + 1];
            const right = &t.leaves.items[r];
            if (left.count + right.count >= B) {
                if (i == 0) {
                    insertLeafAt(left, left.count, right.keys[0], right.values[0]);
                    removeLeafAt(right, 0);
                } else {
                    left.count -= 1;
                    insertLeafAt(right, 0, left.keys[left.count], left.values[left.count]);
                }
                parent.keys[j + 1] = right.keys[0];
            } else {
                const first: usize = left.count;
                const rcount: usize = right.count;
                const end = first + rcount;
                @memcpy(left.keys[first..end], right.keys[0..rcount]);
                @memcpy(left.values[first..end], right.values[0..rcount]);
                left.count = @intCast(end);
                left.next = right.next;
                t.recycleLeaf(r);
                removeBranchAt(parent, j + 1);
            }
            parent.keys[j] = left.keys[0];
        }

        fn rebalanceBranch(t: *Self, parent: *BranchPage, i: usize) void {
            const j = i -| 1;
            const left = &t.branches.items[parent.children[j]];
            const r = parent.children[j + 1];
            const right = &t.branches.items[r];
            if (left.count + right.count >= B) {
                if (i == 0) {
                    insertBranchAt(left, left.count, right.keys[0], right.children[0]);
                    removeBranchAt(right, 0);
                } else {
                    left.count -= 1;
                    insertBranchAt(right, 0, left.keys[left.count], left.children[left.count]);
                }
                parent.keys[j + 1] = right.keys[0];
            } else {
                const first: usize = left.count;
                const rcount: usize = right.count;
                const end = first + rcount;
                @memcpy(left.keys[first..end], right.keys[0..rcount]);
                @memcpy(left.children[first..end], right.children[0..rcount]);
                left.count = @intCast(end);
                t.recycleBranch(r);
                removeBranchAt(parent, j + 1);
            }
            parent.keys[j] = left.keys[0];
        }

        fn erase(t: *Self, k: Key) u64 {
            var path: [8]u32 = undefined;
            var slots: [8]usize = undefined;
            var p = t.root;
            for (0..t.height) |d| {
                const page = &t.branches.items[p];
                path[d] = p;
                slots[d] = findBranch(page, k);
                p = page.children[slots[d]];
            }
            const leaf_page = &t.leaves.items[p];
            const i = findLeaf(leaf_page, k);
            if (i == leaf_page.count or leaf_page.keys[i] != k) return 0;
            const old = leaf_page.values[i];
            removeLeafAt(leaf_page, i);

            if (t.height > 0) {
                var depth = t.height - 1;
                var parent = &t.branches.items[path[depth]];
                var pos = slots[depth];
                var climb = true;
                if (leaf_page.count < B / 2) {
                    t.rebalanceLeaf(parent, pos);
                } else {
                    const first = leaf_page.keys[0];
                    if (parent.keys[pos] == first) {
                        climb = false;
                    } else {
                        parent.keys[pos] = first;
                        if (pos != 0) climb = false;
                    }
                }
                if (climb) {
                    var branch = parent;
                    while (depth > 0) {
                        depth -= 1;
                        parent = &t.branches.items[path[depth]];
                        pos = slots[depth];
                        if (branch.count < B / 2) {
                            t.rebalanceBranch(parent, pos);
                        } else {
                            const first = branch.keys[0];
                            if (parent.keys[pos] == first) break;
                            parent.keys[pos] = first;
                            if (pos != 0) break;
                        }
                        branch = parent;
                    }
                }
                if (t.branches.items[t.root].count == 1) {
                    const old_root = t.root;
                    t.root = t.branches.items[old_root].children[0];
                    t.recycleBranch(old_root);
                    t.height -= 1;
                }
            }
            return old;
        }

        fn scan(t: *const Self, k: Key, limit: usize) u64 {
            var p = t.leaf(k);
            var i = findLeaf(&t.leaves.items[p], k);
            var left = limit;
            var h = initial;
            while (p != 0 and left != 0) {
                const page = &t.leaves.items[p];
                const count: usize = page.count;
                const take = @min(count - i, left);
                for (page.values[i .. i + take]) |v| {
                    h = fold(h, v);
                }
                left -= take;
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
    defer tree.deinit();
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
    if (std.mem.eql(u8, mode, "key16")) return replay(u128, a, input);
    return invalid;
}
