const std = @import("std");
const idx = @import("index.zig");
const Trail = @import("trail.zig").Trail;
const Plan = @import("plan.zig").Plan;
const Allocator = std.mem.Allocator;
const Out = std.ArrayListUnmanaged(u8);

fn label(a: Allocator, out: *Out, input: []const u8, name: idx.Span, version: idx.Span) !void {
    try out.appendSlice(a, name.get(input));
    try out.append(a, '@');
    try out.appendSlice(a, version.get(input));
}

pub fn write(a: Allocator, db: *const idx.Index, input: []const u8, project: idx.Project, trail: *const Trail, solved: bool, out: *Out) !void {
    try out.appendSlice(a, "# ");
    try label(a, out, input, project.name, project.version);
    try out.append(a, '\n');
    if (!solved) {
        try out.appendSlice(a, "!\n");
        return;
    }
    var plan = try Plan.build(a, db, trail, project.edges);
    defer plan.deinit(a);
    for (plan.order.items) |p| {
        const release = db.releases.items[plan.selected[p]];
        try label(a, out, input, db.packages.items[p].name, release.text);
        for (db.edges.items[release.edges.start..release.edges.end]) |e| {
            try out.append(a, ' ');
            const q = e.pkg;
            try label(a, out, input, db.packages.items[q].name, db.releases.items[plan.selected[q]].text);
        }
        try out.append(a, '\n');
    }
    try out.appendSlice(a, ".\n");
}
