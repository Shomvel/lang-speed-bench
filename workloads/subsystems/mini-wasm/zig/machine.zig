const std = @import("std");
const same_type = @import("binary.zig").same_type;
const wasm_numeric = @import("numeric.zig").wasm_numeric;
const Instruction = @import("model.zig").Instruction;
const Frame = @import("model.zig").Frame;
const Label = @import("model.zig").Label;
const Function = @import("model.zig").Function;
const Store = @import("model.zig").Store;
const Machine = @import("model.zig").Machine;
const List = @import("model.zig").List;
const grow_bytes = @import("model.zig").grow_bytes;
const Stack = List(u64);

comptime {
    if (@sizeOf(Instruction) != 16) @compileError("Instruction must be 16 bytes");
    if (@sizeOf(Frame) != 12) @compileError("Frame must be 12 bytes");
    if (@sizeOf(Label) != 12) @compileError("Label must be 12 bytes");
    if (@sizeOf(Function) != 20) @compileError("Function must be 20 bytes");
}

fn grow_memory(a: std.mem.Allocator, s: *Store, address: usize, delta_u64: u64) u64 {
    @branchHint(.cold);
    const reg = s.memories.items[address];
    const delta: usize = @intCast(delta_u64);
    if (delta == 0) return @intCast(reg.size);
    const pages = reg.size + delta;
    if (pages > reg.maximum or pages > 0x10000) return 0xffffffff;

    const size = reg.size * 0x10000;
    const base = if (reg.offset + size == s.bytes.items.len) reg.offset else s.bytes.items.len;
    const end = base + pages * 0x10000;
    if (end > 0x10000000) return 0xffffffff;

    grow_bytes(a, &s.bytes, end);
    if (base != reg.offset) {
        // Only non-tail regions move, always to the old end of the arena.
        @memcpy(s.bytes.items[base..][0..size], s.bytes.items[reg.offset..][0..size]);
    }
    s.memories.items[address] = .{ .offset = base, .size = pages, .maximum = reg.maximum };
    return @intCast(reg.size);
}

inline fn load_mem(comptime T: type, comptime Ext: type, mem: []const u8, slot: *u64, offset: u64) bool {
    const ea: usize = @intCast((slot.* & 0xffffffff) + offset);
    if (ea + @sizeOf(T) > mem.len) {
        @branchHint(.cold);
        return false;
    }
    const v = std.mem.readInt(T, mem[ea..][0..@sizeOf(T)], .little);
    slot.* = switch (Ext) {
        u32 => @as(u32, @bitCast(@as(i32, v))),
        i64 => @as(u64, @bitCast(@as(i64, v))),
        u64 => @as(u64, v),
        else => unreachable,
    };
    return true;
}

inline fn store_mem(comptime T: type, mem: []u8, addr: u64, value: u64, offset: u64) bool {
    const ea: usize = @intCast((addr & 0xffffffff) + offset);
    if (ea + @sizeOf(T) > mem.len) {
        @branchHint(.cold);
        return false;
    }
    std.mem.writeInt(T, mem[ea..][0..@sizeOf(T)], @as(T, @truncate(value)), .little);
    return true;
}

fn grow_stack(a: std.mem.Allocator, stack: *Stack) bool {
    @branchHint(.cold);
    if (stack.items.len >= 0x40000) return false;
    const target = @min(@max(stack.capacity * 2, 256), 0x40000);
    stack.ensureTotalCapacityPrecise(a, target) catch @panic("allocation failed");
    return true;
}

inline fn push_slot(a: std.mem.Allocator, stack: *Stack, val: u64) bool {
    if (stack.items.len == stack.capacity) {
        @branchHint(.cold);
        if (!grow_stack(a, stack)) return false;
    }
    stack.appendAssumeCapacity(val);
    return true;
}

fn enter_function(a: std.mem.Allocator, s: *const Store, vm: *Machine, fid: usize) bool {
    const f = s.funcs.items[fid];
    const argc = s.signatures.items[f.signature].argc;
    const base = vm.stack.items.len - argc;
    const need = base + f.nlocals;
    if (vm.frames.items.len >= 0x400 or need > 0x40000) {
        @branchHint(.cold);
        return false;
    }
    if (need > vm.stack.capacity) {
        @branchHint(.cold);
        const target = @min(@max(need, @max(vm.stack.capacity * 2, 256)), 0x40000);
        vm.stack.ensureTotalCapacityPrecise(a, target) catch @panic("allocation failed");
    }
    vm.frames.append(a, .{
        .pc = f.entry,
        .base = @intCast(base),
        .fid = @intCast(fid),
    }) catch @panic("allocation failed");
    const locals = vm.stack.addManyAsSliceAssumeCapacity(f.nlocals - argc);
    @memset(locals, 0);
    return true;
}

inline fn active_mem(s: *Store, mem_id: usize) []u8 {
    if (mem_id == 0) return s.bytes.items[0..0];
    const reg = s.memories.items[mem_id - 1];
    return s.bytes.items[reg.offset .. reg.offset + reg.size * 0x10000];
}

pub fn wasm_execute(a: std.mem.Allocator, s: *Store, vm: *Machine, entry: usize) usize {
    vm.frames.clearRetainingCapacity();
    vm.result = .{ .ty = 0, .bits = 0 };
    if (!enter_function(a, s, vm, entry)) {
        @branchHint(.cold);
        return 4;
    }

    const stack = &vm.stack;
    var fid: usize = entry;
    const f0 = s.funcs.items[fid];
    var pc: usize = f0.entry;
    var base: usize = vm.frames.items[vm.frames.items.len - 1].base;
    var nlocals: usize = f0.nlocals;
    var mem_id: usize = f0.mem;
    var mem: []u8 = active_mem(s, mem_id);

    var fuel: usize = 500_000_000;
    while (true) {
        if (fuel == 0) {
            @branchHint(.cold);
            return 4;
        }
        fuel -= 1;
        const ins = s.code.items[pc];
        pc += 1;
        const arg = ins.arg;
        switch (ins.opcode) {
            0 => return 3,
            4 => {
                if (stack.pop().? == 0) pc = @intCast(arg);
            },
            5 => pc = @intCast(arg),
            12...14 => {
                if (ins.opcode == 13 and stack.pop().? == 0) continue;
                // The final br_table entry is the default target.
                const target: usize = if (ins.opcode == 14)
                    s.jumps.items[@as(usize, @intCast(arg)) + @min(@as(usize, @intCast(stack.pop().?)), @as(usize, ins.aux))]
                else
                    @intCast(arg);
                const label = s.labels.items[target];
                const keep: ?u64 = if (label.result != 0) stack.pop().? else null;
                stack.shrinkRetainingCapacity(base + nlocals + label.height);
                if (keep) |value| stack.appendAssumeCapacity(value);
                pc = label.dest;
            },
            15 => {
                const ty = s.signatures.items[s.funcs.items[fid].signature].result;
                const bits = if (ty != 0) stack.pop().? else 0;
                stack.shrinkRetainingCapacity(base);
                _ = vm.frames.pop().?;
                if (vm.frames.items.len == 0) {
                    @branchHint(.cold);
                    vm.result = .{ .ty = ty, .bits = bits };
                    return 0;
                }
                if (ty != 0) stack.appendAssumeCapacity(bits);
                const caller = vm.frames.items[vm.frames.items.len - 1];
                pc = caller.pc;
                base = caller.base;
                fid = caller.fid;
                const cf = s.funcs.items[fid];
                nlocals = cf.nlocals;
                mem_id = cf.mem;
                mem = active_mem(s, mem_id);
            },
            16, 17 => {
                var callee: usize = @intCast(arg);
                if (ins.opcode == 17) {
                    const table = s.tables.items[s.funcs.items[fid].table - 1];
                    const index: usize = @intCast(stack.pop().?);
                    if (index >= table.size) {
                        @branchHint(.cold);
                        return 3;
                    }
                    const element = s.elements.items[table.offset + index];
                    if (element == 0) {
                        @branchHint(.cold);
                        return 3;
                    }
                    callee = element - 1;
                    if (!same_type(s, s.funcs.items[callee].signature, @intCast(arg))) {
                        @branchHint(.cold);
                        return 3;
                    }
                }
                vm.frames.items[vm.frames.items.len - 1].pc = @intCast(pc);
                if (!enter_function(a, s, vm, callee)) {
                    @branchHint(.cold);
                    return 4;
                }
                fid = callee;
                const cf = s.funcs.items[fid];
                pc = cf.entry;
                base = vm.frames.items[vm.frames.items.len - 1].base;
                nlocals = cf.nlocals;
                mem_id = cf.mem;
                mem = active_mem(s, mem_id);
            },
            26 => _ = stack.pop().?,
            27 => {
                const cond = stack.pop().?;
                const rhs = stack.pop().?;
                if (cond == 0) stack.items[stack.items.len - 1] = rhs;
            },
            32 => {
                const val = stack.items[base + @as(usize, @intCast(arg))];
                if (!push_slot(a, stack, val)) return 4;
            },
            33 => {
                const value = stack.pop().?;
                stack.items[base + @as(usize, @intCast(arg))] = value;
            },
            34 => stack.items[base + @as(usize, @intCast(arg))] = stack.getLast(),
            35 => {
                if (!push_slot(a, stack, s.globals.items[@intCast(arg)].bits)) return 4;
            },
            36 => s.globals.items[@intCast(arg)].bits = stack.pop().?,
            40, 42, 53 => {
                if (!load_mem(u32, u64, mem, &stack.items[stack.items.len - 1], arg)) return 3;
            },
            41, 43 => {
                if (!load_mem(u64, u64, mem, &stack.items[stack.items.len - 1], arg)) return 3;
            },
            44 => {
                if (!load_mem(i8, u32, mem, &stack.items[stack.items.len - 1], arg)) return 3;
            },
            45, 49 => {
                if (!load_mem(u8, u64, mem, &stack.items[stack.items.len - 1], arg)) return 3;
            },
            46 => {
                if (!load_mem(i16, u32, mem, &stack.items[stack.items.len - 1], arg)) return 3;
            },
            47, 51 => {
                if (!load_mem(u16, u64, mem, &stack.items[stack.items.len - 1], arg)) return 3;
            },
            48 => {
                if (!load_mem(i8, i64, mem, &stack.items[stack.items.len - 1], arg)) return 3;
            },
            50 => {
                if (!load_mem(i16, i64, mem, &stack.items[stack.items.len - 1], arg)) return 3;
            },
            52 => {
                if (!load_mem(i32, i64, mem, &stack.items[stack.items.len - 1], arg)) return 3;
            },
            54, 56, 62 => {
                const val = stack.pop().?;
                const addr = stack.pop().?;
                if (!store_mem(u32, mem, addr, val, arg)) return 3;
            },
            55, 57 => {
                const val = stack.pop().?;
                const addr = stack.pop().?;
                if (!store_mem(u64, mem, addr, val, arg)) return 3;
            },
            58, 60 => {
                const val = stack.pop().?;
                const addr = stack.pop().?;
                if (!store_mem(u8, mem, addr, val, arg)) return 3;
            },
            59, 61 => {
                const val = stack.pop().?;
                const addr = stack.pop().?;
                if (!store_mem(u16, mem, addr, val, arg)) return 3;
            },
            63 => {
                if (!push_slot(a, stack, @intCast(mem.len >> 16))) return 4;
            },
            64 => {
                const top = &stack.items[stack.items.len - 1];
                top.* = grow_memory(a, s, mem_id - 1, top.*);
                mem = active_mem(s, mem_id);
            },
            65...68 => {
                if (!push_slot(a, stack, arg)) return 4;
            },
            0x45 => {
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(u32, @truncate(lhs.*)) == 0);
            },
            0x46 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(u32, @truncate(lhs.*)) == @as(u32, @truncate(rhs)));
            },
            0x47 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(u32, @truncate(lhs.*)) != @as(u32, @truncate(rhs)));
            },
            0x48 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(i32, @bitCast(@as(u32, @truncate(lhs.*)))) < @as(i32, @bitCast(@as(u32, @truncate(rhs)))));
            },
            0x49 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(u32, @truncate(lhs.*)) < @as(u32, @truncate(rhs)));
            },
            0x4a => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(i32, @bitCast(@as(u32, @truncate(lhs.*)))) > @as(i32, @bitCast(@as(u32, @truncate(rhs)))));
            },
            0x4b => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(u32, @truncate(lhs.*)) > @as(u32, @truncate(rhs)));
            },
            0x4c => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(i32, @bitCast(@as(u32, @truncate(lhs.*)))) <= @as(i32, @bitCast(@as(u32, @truncate(rhs)))));
            },
            0x4d => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(u32, @truncate(lhs.*)) <= @as(u32, @truncate(rhs)));
            },
            0x4e => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(i32, @bitCast(@as(u32, @truncate(lhs.*)))) >= @as(i32, @bitCast(@as(u32, @truncate(rhs)))));
            },
            0x4f => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(u32, @truncate(lhs.*)) >= @as(u32, @truncate(rhs)));
            },
            0x50 => {
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(lhs.* == 0);
            },
            0x51 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(lhs.* == rhs);
            },
            0x52 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(lhs.* != rhs);
            },
            0x53 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(i64, @bitCast(lhs.*)) < @as(i64, @bitCast(rhs)));
            },
            0x54 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(lhs.* < rhs);
            },
            0x55 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(i64, @bitCast(lhs.*)) > @as(i64, @bitCast(rhs)));
            },
            0x56 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(lhs.* > rhs);
            },
            0x57 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(i64, @bitCast(lhs.*)) <= @as(i64, @bitCast(rhs)));
            },
            0x58 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(lhs.* <= rhs);
            },
            0x59 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(@as(i64, @bitCast(lhs.*)) >= @as(i64, @bitCast(rhs)));
            },
            0x5a => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @intFromBool(lhs.* >= rhs);
            },
            0x67 => {
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @clz(@as(u32, @truncate(lhs.*)));
            },
            0x68 => {
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @ctz(@as(u32, @truncate(lhs.*)));
            },
            0x69 => {
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @popCount(@as(u32, @truncate(lhs.*)));
            },
            0x6a => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @as(u32, @truncate(lhs.*)) +% @as(u32, @truncate(rhs));
            },
            0x6b => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @as(u32, @truncate(lhs.*)) -% @as(u32, @truncate(rhs));
            },
            0x6c => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @as(u32, @truncate(lhs.*)) *% @as(u32, @truncate(rhs));
            },
            0x71 => {
                const rhs = stack.pop().?;
                stack.items[stack.items.len - 1] &= rhs;
            },
            0x72 => {
                const rhs = stack.pop().?;
                stack.items[stack.items.len - 1] |= rhs;
            },
            0x73 => {
                const rhs = stack.pop().?;
                stack.items[stack.items.len - 1] ^= rhs;
            },
            0x74 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @as(u32, @truncate(lhs.*)) << @as(u5, @truncate(rhs));
            },
            0x75 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @as(u32, @bitCast(@as(i32, @bitCast(@as(u32, @truncate(lhs.*)))) >> @as(u5, @truncate(rhs))));
            },
            0x76 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @as(u32, @truncate(lhs.*)) >> @as(u5, @truncate(rhs));
            },
            0x77 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = std.math.rotl(u32, @as(u32, @truncate(lhs.*)), @as(u5, @truncate(rhs)));
            },
            0x78 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = std.math.rotr(u32, @as(u32, @truncate(lhs.*)), @as(u5, @truncate(rhs)));
            },
            0x79 => {
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @clz(lhs.*);
            },
            0x7a => {
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @ctz(lhs.*);
            },
            0x7b => {
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @popCount(lhs.*);
            },
            0x7c => {
                const rhs = stack.pop().?;
                stack.items[stack.items.len - 1] +%= rhs;
            },
            0x7d => {
                const rhs = stack.pop().?;
                stack.items[stack.items.len - 1] -%= rhs;
            },
            0x7e => {
                const rhs = stack.pop().?;
                stack.items[stack.items.len - 1] *%= rhs;
            },
            0x83 => {
                const rhs = stack.pop().?;
                stack.items[stack.items.len - 1] &= rhs;
            },
            0x84 => {
                const rhs = stack.pop().?;
                stack.items[stack.items.len - 1] |= rhs;
            },
            0x85 => {
                const rhs = stack.pop().?;
                stack.items[stack.items.len - 1] ^= rhs;
            },
            0x86 => {
                const rhs = stack.pop().?;
                stack.items[stack.items.len - 1] <<= @as(u6, @truncate(rhs));
            },
            0x87 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @bitCast(@as(i64, @bitCast(lhs.*)) >> @as(u6, @truncate(rhs)));
            },
            0x88 => {
                const rhs = stack.pop().?;
                stack.items[stack.items.len - 1] >>= @as(u6, @truncate(rhs));
            },
            0x89 => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = std.math.rotl(u64, lhs.*, @as(u6, @truncate(rhs)));
            },
            0x8a => {
                const rhs = stack.pop().?;
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = std.math.rotr(u64, lhs.*, @as(u6, @truncate(rhs)));
            },
            0xa7 => {
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @as(u32, @truncate(lhs.*));
            },
            0xac => {
                const lhs = &stack.items[stack.items.len - 1];
                lhs.* = @bitCast(@as(i64, @as(i32, @bitCast(@as(u32, @truncate(lhs.*))))));
            },
            0xad, 0xbc...0xbf => {},
            else => {
                const rhs = if (ins.aux == 2) stack.pop().? else 0;
                const lhs = &stack.items[stack.items.len - 1];
                const num = wasm_numeric(ins.opcode, lhs.*, rhs);
                if (num.ty == 0) {
                    @branchHint(.cold);
                    return 3;
                }
                lhs.* = num.bits;
            },
        }
    }
}
