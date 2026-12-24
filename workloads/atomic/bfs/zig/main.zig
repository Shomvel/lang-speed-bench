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
    failed: bool = false,

    fn append(batch: *Batch, vertex: u32) void {
        batch.found.append(vertex) catch {
            batch.failed = true;
        };
    }
};

const Level = struct {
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

    fn bfs_step(level: Level, lane: usize, batch: *Batch) void {
        const g = level.graph;
        const count = if (level.bottom) g.size() else level.frontier.len;
        const begin = count * lane / level.threads;
        const end = count * (lane + 1) / level.threads;
        if (level.bottom) {
            for (begin..end) |v| {
                if (level.marks[v].load(.monotonic) != 0) continue;
                for (g.adjacent(v)) |u| {
                    if ((level.bits[u / 64] >> @truncate(u)) & 1 == 1) {
                        if (level.claim(v)) batch.append(@intCast(v));
                        break;
                    }
                }
            }
        } else {
            for (level.frontier[begin..end]) |u| {
                for (g.adjacent(u)) |v| {
                    if (level.claim(v)) {
                        batch.append(v);
                        batch.work += g.adjacent(v).len;
                    }
                }
            }
        }
    }

    fn execute(level: Level, batches: []Batch) !void {
        var workers: [3]std.Thread = undefined;
        var started: usize = 0;
        defer for (workers[0..started]) |worker| worker.join();
        for (1..level.threads) |lane| {
            workers[started] = try std.Thread.spawn(.{}, bfs_step, .{ level, lane, &batches[lane] });
            started += 1;
        }
        level.bfs_step(0, &batches[0]);
    }
};

fn bfs_walk(a: Allocator, g: Graph, root: u32, threads: usize, out: *std.ArrayList(u8)) !void {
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
            .graph = g,
            .marks = marks,
            .frontier = frontier.items,
            .bits = bits,
            .depth = @intCast(histogram.items.len + 1),
            .bottom = bottom,
            .threads = threads,
        };
        var batches: [4]Batch = undefined;
        var initialized: usize = 0;
        defer for (batches[0..initialized]) |*b| b.found.deinit();
        for (batches[0..threads]) |*batch| {
            batch.* = .{ .found = try Queue.initCapacity(a, 256) };
            initialized += 1;
        }
        try level.execute(&batches);
        frontier.clearRetainingCapacity();
        scout = 0;
        for (batches[0..threads]) |batch| {
            if (batch.failed) return error.OutOfMemory;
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

pub fn run(a: Allocator, mode: []const u8, input: []const u8) ![]u8 {
    const threads: usize = if (std.mem.eql(u8, mode, "1t")) 1 else if (std.mem.eql(u8, mode, "4t")) 4 else return invalid;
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
    for (0..k) |i| try bfs_walk(a, g, word(input, 4 + i), threads, &out);
    return out.toOwnedSlice();
}
