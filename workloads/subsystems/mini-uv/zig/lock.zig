const std = @import("std");
const idx = @import("index.zig");
const Trail = @import("trail.zig").Trail;
const Plan = @import("plan.zig").Plan;
const Out = std.ArrayList(u8);

fn label(out: *Out, input: []const u8, name: idx.Span, version: idx.Span) !void {
    try out.appendSlice(name.get(input));
    try out.append('@');
    try out.appendSlice(version.get(input));
}

pub fn write(db: *const idx.Index, input: []const u8, project: idx.Project, trail: *const Trail, solved: bool, out: *Out) !void {
    try out.appendSlice("# ");
    try label(out, input, project.name, project.version);
    try out.append('\n');
    if (!solved) {
        try out.appendSlice("!\n");
        return;
    }
    var plan = try Plan.build(out.allocator, db, trail, project.edges);
    defer plan.deinit();
    for (plan.order.items) |p| {
        const release = db.releases.items[plan.selected[p]];
        try label(out, input, db.packages.items[p].name, release.text);
        for (db.edges.items[release.edges.start..release.edges.end]) |e| {
            try out.append(' ');
            const q = e.pkg;
            try label(out, input, db.packages.items[q].name, db.releases.items[plan.selected[q]].text);
        }
        try out.append('\n');
    }
    try out.appendSlice(".\n");
}
