const std = @import("std");
const builtin = @import("builtin");
const Allocator = std.mem.Allocator;
const Mark = std.atomic.Value(u32);
const Queue = std.ArrayList(u32);
const invalid = error.InvalidGraph;

fn word(input: []const u8, i: usize) u32 {
    return std.mem.readInt(u32, input[4 * i ..][0..4], .little);
}

const Graph = struct {
    offsets: []const u32,
    neighbors: []const u32,
    fn size(g: Graph) usize {
        return g.offsets.len - 1;
    }
    fn degree(g: Graph, v: usize) usize {
        return g.offsets[v + 1] - g.offsets[v];
    }
    fn adjacent(g: Graph, v: usize) []const u32 {
        return g.neighbors[g.offsets[v]..g.offsets[v + 1]];
    }
};

const Batch = struct {
    found: Queue align(64),
    work: usize = 0,
};

const Level = struct {
    graph: Graph,
    marks: []Mark,
    frontier: []const u32,
    bits: []const u64,
    depth: u32,
    bottom: bool,

    fn claim(level: Level, comptime parallel: bool, v: usize) bool {
        const cell = &level.marks[v];
        if (cell.load(.monotonic) != 0) return false;
        if (!parallel) {
            cell.store(level.depth, .monotonic);
            return true;
        }
        return cell.cmpxchgStrong(0, level.depth, .monotonic, .monotonic) == null;
    }

    fn top_down(level: Level, comptime parallel: bool, lane: usize, batch: *Batch) !void {
        const g = level.graph;
        const threads: usize = if (parallel) 4 else 1;
        const count = level.frontier.len;
        const begin = count * lane / threads;
        const end = count * (lane + 1) / threads;
        var work: usize = 0;
        for (level.frontier[begin..end]) |u| {
            for (g.adjacent(u)) |v| {
                if (level.claim(parallel, v)) {
                    try batch.found.append(v);
                    work += g.degree(v);
                }
            }
        }
        batch.work = work;
    }

    fn bottom_up(level: Level, comptime parallel: bool, lane: usize, batch: *Batch) !void {
        const g = level.graph;
        const threads: usize = if (parallel) 4 else 1;
        const count = g.size();
        const begin = count * lane / threads;
        const end = count * (lane + 1) / threads;
        if (begin == end) return;
        var edge_start: usize = g.offsets[begin];
        for (begin..end) |v| {
            const edge_end: usize = g.offsets[v + 1];
            if (level.marks[v].load(.monotonic) == 0) {
                for (g.neighbors[edge_start..edge_end]) |u| {
                    if ((level.bits[u / 64] >> @truncate(u)) & 1 == 1) {
                        const won = if (parallel)
                            level.marks[v].cmpxchgStrong(0, level.depth, .monotonic, .monotonic) == null
                        else blk: {
                            level.marks[v].store(level.depth, .monotonic);
                            break :blk true;
                        };
                        if (won) try batch.found.append(@intCast(v));
                        break;
                    }
                }
            }
            edge_start = edge_end;
        }
    }

    fn bfs_step(level: Level, comptime parallel: bool, lane: usize, batch: *Batch) !void {
        batch.found.clearRetainingCapacity();
        batch.work = 0;
        if (level.bottom) {
            try level.bottom_up(parallel, lane, batch);
        } else {
            try level.top_down(parallel, lane, batch);
        }
    }
};

const Worker = struct {
    thread: std.Thread align(64) = undefined,
    start: std.Thread.Semaphore = .{},
    done: std.Thread.Semaphore = .{},
    level: ?*const Level = null,
    batch: *Batch = undefined,
    failed: bool = false,

    fn serve(worker: *Worker, lane: usize) void {
        while (true) {
            worker.start.wait();
            const level = worker.level orelse return;
            worker.failed = false;
            level.bfs_step(true, lane, worker.batch) catch {
                worker.failed = true;
            };
            worker.done.post();
        }
    }
};

fn bfs_walk(comptime parallel: bool, a: Allocator, g: Graph, root: u32, workers: []Worker, out: *std.ArrayList(u8)) !void {
    const threads: usize = if (parallel) 4 else 1;
    const marks = try a.alloc(Mark, g.size());
    defer a.free(marks);
    for (marks) |*cell| cell.* = Mark.init(0);
    marks[root].store(1, .monotonic);
    var frontier = try Queue.initCapacity(a, g.size());
    defer frontier.deinit();
    try frontier.append(root);
    var histogram = Queue.init(a);
    defer histogram.deinit();
    const bits = try a.alloc(u64, (g.size() + 63) / 64);
    defer a.free(bits);
    @memset(bits, 0);
    var used_bits = false;
    var batches: [threads]Batch = undefined;
    var inited: usize = 0;
    defer for (batches[0..inited]) |*b| b.found.deinit();
    for (&batches) |*b| {
        b.* = .{ .found = try Queue.initCapacity(a, 256) };
        inited += 1;
    }
    var remaining = g.neighbors.len;
    var scout = g.degree(root);
    var visited: usize = 0;
    var bottom = false;
    while (frontier.items.len != 0) {
        const previous = frontier.items.len;
        try histogram.append(@intCast(previous));
        visited += previous;
        if (scout > remaining / 15) bottom = true;
        if (bottom) {
            if (used_bits) @memset(bits, 0);
            used_bits = true;
            for (frontier.items) |v| bits[v / 64] |= @as(u64, 1) << @truncate(v);
        } else {
            remaining -= scout;
        }
        const level = Level{
            .graph = g,
            .marks = marks,
            .frontier = frontier.items,
            .bits = bits,
            .depth = @intCast(histogram.items.len + 1),
            .bottom = bottom,
        };
        if (parallel) {
            for (workers, 1..) |*worker, lane| {
                worker.level = &level;
                worker.batch = &batches[lane];
                worker.start.post();
            }
            var oom = false;
            level.bfs_step(true, 0, &batches[0]) catch {
                oom = true;
            };
            for (workers) |*worker| {
                worker.done.wait();
                if (worker.failed) oom = true;
            }
            if (oom) return error.OutOfMemory;
        } else {
            _ = workers;
            try level.bfs_step(false, 0, &batches[0]);
        }
        frontier.clearRetainingCapacity();
        scout = 0;
        for (&batches) |*batch| {
            try frontier.appendSlice(batch.found.items);
            scout += batch.work;
        }
        if (bottom and frontier.items.len < previous and frontier.items.len <= g.size() / 18) {
            bottom = false;
            scout = 1;
        }
    }
    const writer = out.writer();
    try writer.writeInt(u32, root, .little);
    try writer.writeInt(u32, @intCast(g.size() - visited), .little);
    try writer.writeInt(u32, @intCast(histogram.items.len), .little);
    for (histogram.items) |count| try writer.writeInt(u32, count, .little);
}

pub fn run(a: Allocator, mode: []const u8, input: []const u8) !std.ArrayList(u8) {
    const parallel = std.mem.eql(u8, mode, "4t") or std.mem.eql(u8, mode, "4tx8");
    const decode = std.mem.eql(u8, mode, "decode");
    if (!parallel and !decode and !std.mem.eql(u8, mode, "1t") and !std.mem.eql(u8, mode, "1tx8")) return invalid;
    if (input.len < 16 or !std.mem.eql(u8, input[0..4], "BFS1")) return invalid;
    const n: usize = word(input, 1);
    const m: usize = word(input, 2);
    const k: usize = word(input, 3);
    if (n == 0 or n > 1 << 22 or m > 1 << 28 or k == 0 or k > 64 or
        input.len != 4 * (5 + k + n + m)) return invalid;
    for (0..k) |i| {
        if (word(input, 4 + i) >= n) return invalid;
    }
    const offsets = try a.alloc(u32, n + 1);
    defer a.free(offsets);
    const neighbors = try a.alloc(u32, m);
    defer a.free(neighbors);
    if (comptime builtin.cpu.arch.endian() == .little) {
        @memcpy(std.mem.sliceAsBytes(offsets), input[4 * (4 + k) .. 4 * (5 + k + n)]);
        if (offsets[0] != 0 or offsets[n] != m) return invalid;
        for (offsets[0..n], offsets[1..]) |lo, hi| {
            if (hi < lo) return invalid;
        }
        @memcpy(std.mem.sliceAsBytes(neighbors), input[4 * (5 + k + n) ..]);
        for (neighbors) |v| {
            if (v >= n) return invalid;
        }
    } else {
        for (0..n + 1) |i| {
            const p = word(input, 4 + k + i);
            if (p > m or (i == 0 and p != 0) or (i > 0 and p < offsets[i - 1])) return invalid;
            offsets[i] = p;
        }
        if (offsets[n] != m) return invalid;
        for (0..m) |i| {
            const v = word(input, 5 + k + n + i);
            if (v >= n) return invalid;
            neighbors[i] = v;
        }
    }
    const g = Graph{ .offsets = offsets, .neighbors = neighbors };
    var out = std.ArrayList(u8).init(a);
    errdefer out.deinit();
    if (decode) {
        try out.appendSlice(input[0..16]);
        return out;
    }
    const repeats: usize = if (std.mem.eql(u8, mode, "1tx8") or std.mem.eql(u8, mode, "4tx8")) 8 else 1;
    if (parallel) {
        var pool: [3]Worker = .{ .{}, .{}, .{} };
        var started: usize = 0;
        defer for (pool[0..started]) |*worker| {
            worker.level = null;
            worker.start.post();
            worker.thread.join();
        };
        for (&pool, 1..) |*worker, lane| {
            worker.thread = try std.Thread.spawn(.{}, Worker.serve, .{ worker, lane });
            started += 1;
        }
        for (0..repeats) |_| {
            for (0..k) |i| try bfs_walk(true, a, g, word(input, 4 + i), pool[0..started], &out);
        }
    } else {
        var empty: [0]Worker = .{};
        for (0..repeats) |_| {
            for (0..k) |i| try bfs_walk(false, a, g, word(input, 4 + i), &empty, &out);
        }
    }
    return out;
}
