const std = @import("std");
const next_byte = @import("binary.zig").next_byte;
const fixed = @import("binary.zig").fixed;
const section = @import("binary.zig").section;
const complete = @import("binary.zig").complete;
const read_name = @import("binary.zig").read_name;
const find_export = @import("binary.zig").find_export;
const wasm_execute = @import("machine.zig").wasm_execute;
const instantiate = @import("loader.zig").instantiate;
const reset_store = @import("model.zig").reset_store;
const List = @import("model.zig").List;
const Reader = @import("model.zig").Reader;
const Name = @import("model.zig").Name;
const Signature = @import("model.zig").Signature;
const GlobalSlot = @import("model.zig").GlobalSlot;
const Region = @import("model.zig").Region;
const Export = @import("model.zig").Export;
const Binding = @import("model.zig").Binding;
const Value = @import("model.zig").Value;
const Store = @import("model.zig").Store;
const Checker = @import("model.zig").Checker;
const Machine = @import("model.zig").Machine;

pub fn emit_word(a: std.mem.Allocator, output: *List(u8), bits: u64, size: usize) void {
    for (0..size) |i| {
        output.append(a, @as(u8, @truncate((bits >> @intCast((8 * i)))))) catch @panic("allocation failed");
    }
}

pub fn script_run(a: std.mem.Allocator, src: []const u8, s: *Store, c: *Checker, vm: *Machine, output: *List(u8), strict: bool) bool {
    var rd: Reader = Reader{ .p = 0, .limit = src.len, .bad = false };
    if (fixed(src, &rd, 4) != 0x31574d) {
        return false;
    }
    var serial: usize = 0;
    while (rd.p < rd.limit) {
        const tag: usize = next_byte(src, &rd);
        var status: usize = 0;
        var value: Value = Value{ .ty = 0, .bits = 0 };
        if (tag == 0) {
            reset_store(s);
            serial = 0;
            continue;
        }
        if (tag == 1) {
            const length: usize = fixed(src, &rd, 4);
            var record: Reader = section(&rd, length);
            if (rd.bad) {
                return false;
            }
            const exports_start: usize = s.exports.items.len;
            status = instantiate(a, src, &record, s, c, vm, serial);
            if (status != 0) {
                s.exports.shrinkRetainingCapacity(exports_start);
            }
            serial += 1;
        } else {
            const mod_id: usize = fixed(src, &rd, 4);
            const key_name: Name = read_name(src, &rd, true);
            if ((rd.bad or mod_id >= serial)) {
                return false;
            }
            if (tag == 2) {
                s.bindings.append(a, Binding{ .record = mod_id, .reg_name = key_name }) catch @panic("allocation failed");
                continue;
            }
            const idx: usize = find_export(src, s, mod_id, key_name);
            if (idx == s.exports.items.len) {
                return false;
            }
            const item: Export = s.exports.items[idx];
            if (((tag == 3 or tag == 6) and item.kind == 0)) {
                const argc: usize = fixed(src, &rd, 4);
                const sig: Signature = s.signatures.items[s.funcs.items[item.address].signature];
                if (argc != sig.argc) {
                    return false;
                }
                vm.stack.clearRetainingCapacity();
                if (argc > vm.stack.capacity) {
                    const target = @min(@max(argc, 256), 0x40000);
                    vm.stack.ensureTotalCapacityPrecise(a, target) catch @panic("allocation failed");
                }
                for (0..argc) |i| {
                    const ty: usize = next_byte(src, &rd);
                    const bits: usize = fixed(src, &rd, 8);
                    if ((ty != s.params.items[(sig.params + i)] or ((ty == 125 or ty == 127) and bits > 0xffffffff))) {
                        return false;
                    }
                    vm.stack.appendAssumeCapacity(@intCast(bits));
                }
                if (rd.bad) {
                    return false;
                }
                status = wasm_execute(a, s, vm, item.address);
                if ((tag == 3 and status == 0)) {
                    value = vm.result;
                }
            } else if ((tag == 4 and item.kind == 3)) {
                const glob: GlobalSlot = s.globals.items[item.address];
                value = Value{ .ty = glob.ty, .bits = glob.bits };
            } else if ((tag == 5 and item.kind == 2)) {
                const mem: Region = s.memories.items[(item.address - 1)];
                const n: usize = mem.size * 0x10000;
                emit_word(a, output, @intCast(n), 4);
                output.appendSlice(a, s.bytes.items[mem.offset .. mem.offset + n]) catch @panic("allocation failed");
                continue;
            } else {
                return false;
            }
        }
        if ((strict and status != 0)) {
            return false;
        }
        output.append(a, @as(u8, @truncate(status))) catch @panic("allocation failed");
        output.append(a, @as(u8, @truncate(value.ty))) catch @panic("allocation failed");
        emit_word(a, output, value.bits, 8);
    }
    return complete(&rd);
}
