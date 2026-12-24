const std = @import("std");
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
    fn adjacent(g: Graph, v: usize) []const u32 {
        return g.neighbors[g.offsets[v]..g.offsets[v + 1]];
    }
};

const Batch = struct {
    found: Queue,
    work: usize = 0,
};

const Level = struct {
    allocator: Allocator,
    graph: Graph,
    marks: []Mark,
    frontier: []const u32,
    bits: []const u64,
    depth: u32,
    bottom: bool,
    threads: usize,

    fn claim(level: Level, v: usize) bool {
        const cell = &level.marks[v];
        if (cell.load(.monotonic) != 0) return false;
        if (level.threads == 1) {
            cell.store(level.depth, .monotonic);
            return true;
        }
        return cell.cmpxchgStrong(0, level.depth, .monotonic, .monotonic) == null;
    }

    fn bfs_step(level: Level, lane: usize) !Batch {
        const g = level.graph;
        const count = if (level.bottom) g.size() else level.frontier.len;
        const begin = count * lane / level.threads;
        const end = count * (lane + 1) / level.threads;
        var batch = Batch{ .found = try Queue.initCapacity(level.allocator, 256) };
        errdefer batch.found.deinit();
        if (level.bottom) {
            for (begin..end) |v| {
                if (level.marks[v].load(.monotonic) != 0) continue;
                for (g.adjacent(v)) |u| {
                    if ((level.bits[u / 64] >> @truncate(u)) & 1 == 1) {
                        if (level.claim(v)) try batch.found.append(@intCast(v));
                        break;
                    }
                }
            }
        } else {
            for (level.frontier[begin..end]) |u| {
                for (g.adjacent(u)) |v| {
                    if (level.claim(v)) {
                        try batch.found.append(v);
                        batch.work += g.adjacent(v).len;
                    }
                }
            }
        }
        return batch;
    }

    // Wait for every reader, even if one lane ran out of memory.
    fn execute(level: *const Level, workers: []Worker, batches: []?Batch) void {
        for (workers) |*worker| {
            worker.level = level;
            worker.start.post();
        }
        batches[0] = level.bfs_step(0) catch null;
        for (workers, 1..) |*worker, lane| {
            worker.done.wait();
            batches[lane] = worker.result;
            worker.result = null;
        }
    }
};

const Worker = struct {
    thread: std.Thread = undefined,
    start: std.Thread.Semaphore = .{},
    done: std.Thread.Semaphore = .{},
    level: ?*const Level = null,
    result: ?Batch = null,

    fn serve(worker: *Worker, lane: usize) void {
        while (true) {
            worker.start.wait();
            const level = worker.level orelse return;
            worker.result = level.bfs_step(lane) catch null;
            worker.done.post();
        }
    }
};

fn bfs_walk(a: Allocator, g: Graph, root: u32, workers: []Worker, out: *std.ArrayList(u8)) !void {
    const threads = workers.len + 1;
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
    var remaining = g.neighbors.len;
    var scout = g.adjacent(root).len;
    var visited: usize = 0;
    var bottom = false;
    while (frontier.items.len != 0) {
        const previous = frontier.items.len;
        try histogram.append(@intCast(previous));
        visited += previous;
        if (scout > remaining / 15) bottom = true;
        if (bottom) {
            @memset(bits, 0);
            for (frontier.items) |v| bits[v / 64] |= @as(u64, 1) << @truncate(v);
        } else {
            remaining -= scout;
        }
        const level = Level{
            .allocator = a,
            .graph = g,
            .marks = marks,
            .frontier = frontier.items,
            .bits = bits,
            .depth = @intCast(histogram.items.len + 1),
            .bottom = bottom,
            .threads = threads,
        };
        var batches: [4]?Batch = undefined;
        level.execute(workers, batches[0..threads]);
        defer for (batches[0..threads]) |slot| {
            if (slot) |batch| batch.found.deinit();
        };
        frontier.clearRetainingCapacity();
        scout = 0;
        for (batches[0..threads]) |slot| {
            const batch = slot orelse return error.OutOfMemory;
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
    const g = Graph{ .offsets = offsets, .neighbors = neighbors };
    var out = std.ArrayList(u8).init(a);
    errdefer out.deinit();
    if (decode) {
        try out.appendSlice(input[0..16]);
        return out;
    }
    var pool: [3]Worker = .{ .{}, .{}, .{} };
    var started: usize = 0;
    defer for (pool[0..started]) |*worker| {
        worker.level = null;
        worker.start.post();
        worker.thread.join();
    };
    if (parallel) {
        for (&pool, 1..) |*worker, lane| {
            worker.thread = try std.Thread.spawn(.{}, Worker.serve, .{ worker, lane });
            started += 1;
        }
    }
    const repeats: usize = if (std.mem.eql(u8, mode, "1tx8") or std.mem.eql(u8, mode, "4tx8")) 8 else 1;
    for (0..repeats) |_| {
        for (0..k) |i| try bfs_walk(a, g, word(input, 4 + i), pool[0..started], &out);
    }
    return out;
}
