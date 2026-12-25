const std = @import("std");
const Index = @import("index.zig").Index;
const Solver = @import("solver.zig").Solver;
const lock = @import("lock.zig");

pub fn run(a: std.mem.Allocator, mode: []const u8, input: []const u8) !std.ArrayList(u8) {
    if (!std.mem.eql(u8, mode, "resolve")) return error.BadMode;
    var db = try Index.parse(a, input);
    defer db.deinit(a);
    var out = std.ArrayListUnmanaged(u8){};
    errdefer out.deinit(a);
    for (db.projects.items) |project| {
        var solver = try Solver.init(a, &db);
        defer solver.deinit();
        const ok = try solver.solve(project);
        try lock.write(a, &db, input, project, &solver.trail, ok, &out);
    }
    return out.toManaged(a);
}
