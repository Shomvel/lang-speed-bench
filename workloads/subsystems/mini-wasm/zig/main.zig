const std = @import("std");
const script_run = @import("script.zig").script_run;
const List = @import("model.zig").List;
const Store = @import("model.zig").Store;
const Checker = @import("model.zig").Checker;
const Machine = @import("model.zig").Machine;

pub fn run(a: std.mem.Allocator, mode: []const u8, input: []const u8) !std.ArrayList(u8) {
    const strict = std.mem.eql(u8, mode, "run");
    if (!strict and !std.mem.eql(u8, mode, "spec")) return error.BadMode;
    var output = List(u8){};
    errdefer output.deinit(a);
    var store = Store{};
    defer store.deinit(a);
    var checker = Checker{};
    defer checker.deinit(a);
    var vm = Machine{};
    defer vm.deinit(a);
    if (!script_run(a, input, &store, &checker, &vm, &output, strict)) return error.BadScript;
    return output.toManaged(a);
}
