const std = @import("std");
const Version = @import("semver.zig").Version;
const Interval = @import("semver.zig").Interval;
const Allocator = std.mem.Allocator;
const List = std.ArrayListUnmanaged;

pub const Span = struct {
    start: u32,
    end: u32,
    pub fn get(s: Span, input: []const u8) []const u8 {
        return input[s.start..s.end];
    }
};
pub const Edge = struct { name: Span, req: Span, pkg: u32 = 0, allowed: u64 = 0 };
pub const Release = struct { text: Span, version: Version, edges: Span };
pub const Project = struct { name: Span, version: Span, edges: Span };
pub const Package = struct {
    name: Span,
    releases: Span,
    universe: u64,
};

pub const Index = struct {
    packages: List(Package) = .{},
    releases: List(Release) = .{},
    edges: List(Edge) = .{},
    projects: List(Project) = .{},

    pub fn deinit(db: *Index, a: Allocator) void {
        db.packages.deinit(a);
        db.releases.deinit(a);
        db.edges.deinit(a);
        db.projects.deinit(a);
    }

    pub fn parse(a: Allocator, input: []const u8) !Index {
        if (input.len > std.math.maxInt(u32)) return error.BadIndex;
        var db = Index{};
        errdefer db.deinit(a);
        var r = Reader{ .input = input };
        try r.need('[');
        try r.need('[');
        const budget = @min(input.len, 24 << 20);
        try db.packages.ensureTotalCapacityPrecise(a, budget / 512);
        try db.releases.ensureTotalCapacityPrecise(a, budget / 96);
        try db.edges.ensureTotalCapacityPrecise(a, budget / 24);
        while (!r.eat(']')) {
            if (db.packages.items.len != 0) try r.need(',');
            try r.package(a, &db);
        }
        try r.need(',');
        try r.need('[');
        while (!r.eat(']')) {
            if (db.projects.items.len != 0) try r.need(',');
            try r.project(a, &db);
        }
        try r.need(']');
        if (r.pos != input.len or db.packages.items.len == 0 or db.projects.items.len == 0) return error.BadIndex;
        try db.link(input);
        return db;
    }

    fn linkSpan(db: *Index, input: []const u8, deps: Span) !void {
        var low_bound: usize = 0;
        const npkgs = db.packages.items.len;
        for (db.edges.items[deps.start..deps.end]) |*edge| {
            const target = edge.name.get(input);
            var low = low_bound;
            var high = npkgs;
            while (low < high) {
                const mid = low + (high - low) / 2;
                if (std.mem.lessThan(u8, db.packages.items[mid].name.get(input), target)) low = mid + 1 else high = mid;
            }
            if (low == npkgs) return error.BadEdge;
            const p = db.packages.items[low];
            if (!std.mem.eql(u8, p.name.get(input), target)) return error.BadEdge;
            edge.pkg = @intCast(low);
            low_bound = low + 1;
            const req = edge.req.get(input);
            if (std.mem.eql(u8, req, "*")) {
                edge.allowed = p.universe ^ 1;
                continue;
            }
            const interval = try Interval.parse(req);
            var mask: u64 = 0;
            for (db.releases.items[p.releases.start..p.releases.end], 0..) |rel, off| {
                if (!rel.version.less(interval.hi)) break;
                if (!rel.version.less(interval.lo)) {
                    mask |= @as(u64, 2) << @intCast(off);
                }
            }
            edge.allowed = mask;
        }
    }

    fn link(db: *Index, input: []const u8) !void {
        for (db.releases.items) |r| try db.linkSpan(input, r.edges);
        for (db.projects.items) |p| try db.linkSpan(input, p.edges);
    }
};

const Reader = struct {
    input: []const u8,
    pos: usize = 0,

    fn eat(r: *Reader, want: u8) bool {
        if (r.pos >= r.input.len or r.input[r.pos] != want) return false;
        r.pos += 1;
        return true;
    }
    fn need(r: *Reader, want: u8) !void {
        if (!r.eat(want)) return error.BadIndex;
    }
    fn token(r: *Reader, comptime kind: enum { name, text }) !Span {
        try r.need('"');
        const start = r.pos;
        for (r.input[start..], 0..) |c, off| {
            if (c == '"') {
                if (off == 0) return error.BadToken;
                const end = start + off;
                r.pos = end + 1;
                return .{ .start = @intCast(start), .end = @intCast(end) };
            }
            if (kind == .name) {
                if (!std.ascii.isAlphanumeric(c) and c != '_' and c != '-') return error.BadName;
            } else if (c < 33 or c > 126 or c == '\\') return error.BadToken;
        }
        return error.BadToken;
    }
    fn dependencies(r: *Reader, a: Allocator, db: *Index, owner: []const u8) !Span {
        const start = db.edges.items.len;
        try r.need('[');
        while (!r.eat(']')) {
            const more = db.edges.items.len != start;
            if (more) try r.need(',');
            try r.need('[');
            const target = try r.token(.name);
            const text = target.get(r.input);
            if (std.mem.eql(u8, owner, text)) return error.BadEdge;
            if (more and !std.mem.lessThan(u8, db.edges.getLast().name.get(r.input), text)) return error.BadEdge;
            try r.need(',');
            const req = try r.token(.text);
            try r.need(']');
            try db.edges.append(a, .{ .name = target, .req = req });
        }
        return .{ .start = @intCast(start), .end = @intCast(db.edges.items.len) };
    }
    fn package(r: *Reader, a: Allocator, db: *Index) !void {
        try r.need('[');
        const key = try r.token(.name);
        const owner = key.get(r.input);
        if (db.packages.items.len != 0 and !std.mem.lessThan(u8, db.packages.getLast().name.get(r.input), owner)) return error.BadName;
        try r.need(',');
        try r.need('[');
        const start = db.releases.items.len;
        while (!r.eat(']')) {
            const n = db.releases.items.len - start;
            if (n >= 62) return error.BadIndex;
            if (n != 0) try r.need(',');
            try r.need('[');
            const text = try r.token(.text);
            const v = try Version.parse(text.get(r.input));
            if (n != 0 and !db.releases.getLast().version.less(v)) return error.BadVersion;
            try r.need(',');
            const edges = try r.dependencies(a, db, owner);
            try r.need(']');
            try db.releases.append(a, .{ .text = text, .version = v, .edges = edges });
        }
        try r.need(']');
        const end = db.releases.items.len;
        if (start == end) return error.BadIndex;
        const universe = (@as(u64, 2) << @intCast(end - start)) - 1;
        try db.packages.append(a, .{
            .name = key,
            .releases = .{ .start = @intCast(start), .end = @intCast(end) },
            .universe = universe,
        });
    }
    fn project(r: *Reader, a: Allocator, db: *Index) !void {
        try r.need('[');
        const key = try r.token(.name);
        try r.need(',');
        const version = try r.token(.text);
        _ = try Version.parse(version.get(r.input));
        try r.need(',');
        const edges = try r.dependencies(a, db, "");
        try r.need(']');
        try db.projects.append(a, .{ .name = key, .version = version, .edges = edges });
    }
};
