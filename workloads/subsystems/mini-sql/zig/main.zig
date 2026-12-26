const std = @import("std");
const cat = @import("catalog.zig");
const Query = @import("syntax.zig").Query;
const Plan = @import("plan.zig").Plan;
const vec = @import("vectors.zig");
const Groups = @import("aggregate.zig").Groups;

fn sql_execute(a: cat.A, db: *const cat.Catalog, q: *const Query, p: *Plan, b: *vec.Batch, out: *cat.List(u8)) !void {
    for (p.joins.items) |*j| try vec.sql_build(a, db, &p.scans[j.table], j, b);
    var groups = Groups{};
    defer groups.deinit(a);
    try groups.init(a, p, q);
    const scan = &p.scans[p.base];
    var i = scan.first;
    while (i < scan.after) : (i += cat.width) {
        vec.sql_scan(db, scan, i, b);
        for (p.joins.items) |*j| {
            if (b.n == 0) break;
            vec.sql_probe(db, j, b);
        }
        if (b.n == 0) continue;
        for (q.fields.items, 0..) |*f, k| try vec.sql_evaluate(db, f, k, b);
        try groups.sql_aggregate(a, p, b);
    }
    try groups.render(a, db, p, q, out);
}

pub fn run(a: std.mem.Allocator, mode: []const u8, input: []const u8) !std.ArrayList(u8) {
    if (!std.mem.eql(u8, mode, "query")) return cat.bad;
    var reader = cat.Reader{ .data = input };
    var db = cat.Catalog{};
    defer db.deinit(a);
    try db.load(a, &reader);
    const n = try reader.int();
    if (n == 0 or n > 64) return cat.bad;
    var out = cat.List(u8){};
    errdefer out.deinit(a);
    var batch: vec.Batch = undefined;
    for (0..n) |_| {
        var q = Query{};
        defer q.deinit(a);
        try q.parse(a, try reader.text());
        var p = Plan{};
        defer p.deinit(a);
        try p.bind(a, &db, &q);
        try sql_execute(a, &db, &q, &p, &batch, &out);
    }
    if (reader.data.len != 0) return cat.bad;
    return out.toManaged(a);
}
