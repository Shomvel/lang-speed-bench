const std = @import("std");
const Version = @import("semver.zig").Version;
const Interval = @import("semver.zig").Interval;
const Allocator = std.mem.Allocator;
const List = std.ArrayList;

pub const Span = struct {
    start: usize,
    end: usize,
    pub fn get(s: Span, input: []const u8) []const u8 {
        return input[s.start..s.end];
    }
};
pub const Edge = struct { name: Span, req: Span, pkg: usize = 0, allowed: u64 = 0 };
pub const Release = struct { text: Span, version: Version, edges: Span };
pub const Project = struct { name: Span, version: Span, edges: Span };
pub const Package = struct {
    name: Span,
    releases: Span,

    pub fn universe(p: Package) u64 {
        return (@as(u64, 2) << @intCast(p.releases.end - p.releases.start)) - 1;
    }
};

pub const Index = struct {
    packages: List(Package),
    releases: List(Release),
    edges: List(Edge),
    projects: List(Project),

    pub fn deinit(db: *Index) void {
        db.packages.deinit();
        db.releases.deinit();
        db.edges.deinit();
        db.projects.deinit();
    }

    pub fn parse(a: Allocator, input: []const u8) !Index {
        var db = Index{
            .packages = List(Package).init(a),
            .releases = List(Release).init(a),
            .edges = List(Edge).init(a),
            .projects = List(Project).init(a),
        };
        errdefer db.deinit();
        var r = Reader{ .input = input };
        try r.need('[');
        try r.need('[');
        const budget = @min(input.len, 24 << 20);
        try db.packages.ensureTotalCapacityPrecise(budget / 512);
        try db.releases.ensureTotalCapacityPrecise(budget / 96);
        try db.edges.ensureTotalCapacityPrecise(budget / 24);
        while (!r.eat(']')) {
            if (db.packages.items.len != 0) try r.need(',');
            try r.package(&db);
        }
        try r.need(',');
        try r.need('[');
        while (!r.eat(']')) {
            if (db.projects.items.len != 0) try r.need(',');
            try r.project(&db);
        }
        try r.need(']');
        if (r.pos != input.len or db.packages.items.len == 0 or db.projects.items.len == 0) return error.BadIndex;
        try db.link(input);
        return db;
    }

    fn link(db: *Index, input: []const u8) !void {
        for (db.edges.items) |*edge| {
            const target = edge.name.get(input);
            var low: usize = 0;
            var high = db.packages.items.len;
            while (low < high) {
                const mid = (low + high) / 2;
                if (std.mem.lessThan(u8, db.packages.items[mid].name.get(input), target)) low = mid + 1 else high = mid;
            }
            if (low == db.packages.items.len) return error.BadEdge;
            const p = db.packages.items[low];
            if (!std.mem.eql(u8, p.name.get(input), target)) return error.BadEdge;
            edge.pkg = low;
            const interval = try Interval.parse(edge.req.get(input));
            for (p.releases.start..p.releases.end) |i| {
                if (interval.contains(db.releases.items[i].version)) {
                    edge.allowed |= @as(u64, 2) << @intCast(i - p.releases.start);
                }
            }
        }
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
        while (r.pos < r.input.len and r.input[r.pos] != '"') {
            const c = r.input[r.pos];
            if (kind == .name) {
                if (!std.ascii.isAlphanumeric(c) and c != '_' and c != '-') return error.BadName;
            } else if (c < 33 or c > 126 or c == '\\') return error.BadToken;
            r.pos += 1;
        }
        const end = r.pos;
        if (start == end) return error.BadToken;
        try r.need('"');
        return .{ .start = start, .end = end };
    }
    fn dependencies(r: *Reader, db: *Index, owner: []const u8) !Span {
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
            try db.edges.append(.{ .name = target, .req = req });
        }
        return .{ .start = start, .end = db.edges.items.len };
    }
    fn package(r: *Reader, db: *Index) !void {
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
            const edges = try r.dependencies(db, owner);
            try r.need(']');
            try db.releases.append(.{ .text = text, .version = v, .edges = edges });
        }
        try r.need(']');
        if (start == db.releases.items.len) return error.BadIndex;
        try db.packages.append(.{ .name = key, .releases = .{ .start = start, .end = db.releases.items.len } });
    }
    fn project(r: *Reader, db: *Index) !void {
        try r.need('[');
        const key = try r.token(.name);
        try r.need(',');
        const version = try r.token(.text);
        _ = try Version.parse(version.get(r.input));
        try r.need(',');
        const edges = try r.dependencies(db, "");
        try r.need(']');
        try db.projects.append(.{ .name = key, .version = version, .edges = edges });
    }
};
