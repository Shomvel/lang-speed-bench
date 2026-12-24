const std = @import("std");
const same_type = @import("binary.zig").same_type;
const wasm_numeric = @import("numeric.zig").wasm_numeric;
const Instruction = @import("model.zig").Instruction;
const Store = @import("model.zig").Store;
const Machine = @import("model.zig").Machine;
const grow_bytes = @import("model.zig").grow_bytes;
const Stack = std.ArrayList(usize);

fn push(stack: *Stack, value: usize) void {
    stack.append(value) catch @panic("allocation failed");
}

fn grow_memory(s: *Store, address: usize, delta: usize) usize {
    const reg = s.memories.items[address];
    if (delta == 0) return reg.size;
    const pages = reg.size + delta;
    if (pages > reg.maximum or pages > 0x10000) return 0xffffffff;

    const size = reg.size * 0x10000;
    const base = if (reg.offset + size == s.bytes.items.len) reg.offset else s.bytes.items.len;
    const end = base + pages * 0x10000;
    if (end > 0x10000000) return 0xffffffff;

    grow_bytes(&s.bytes, end);
    if (base != reg.offset) {
        // Only non-tail regions move, always to the old end of the arena.
        @memcpy(s.bytes.items[base..][0..size], s.bytes.items[reg.offset..][0..size]);
    }
    s.memories.items[address] = .{ .offset = base, .size = pages, .maximum = reg.maximum };
    return reg.size;
}

fn access_memory(s: *Store, stack: *Stack, address: usize, ins: Instruction) bool {
    const mem = s.memories.items[address];
    const writing = ins.opcode >= 54;
    const width = @as(usize, 1) << @intCast(ins.aux & 3);
    const value = if (writing) stack.pop().? else 0;
    const offset = (stack.pop().? & 0xffffffff) + ins.arg;
    if (offset + width > mem.size * 0x10000) return false;

    const start = mem.offset + offset;
    var loaded: usize = switch (width) {
        inline 1, 2, 4, 8 => |n| blk: {
            const Int = std.meta.Int(.unsigned, n * 8);
            const bytes = s.bytes.items[start..][0..n];
            if (writing) {
                std.mem.writeInt(Int, bytes, @truncate(value), .little);
                return true;
            }
            break :blk std.mem.readInt(Int, bytes, .little);
        },
        else => unreachable,
    };
    if (ins.aux & 4 != 0 and loaded & (@as(usize, 1) << @intCast(width * 8 - 1)) != 0) {
        loaded |= @as(usize, std.math.maxInt(usize)) << @intCast(width * 8);
        if (ins.aux >> 8 == 127) loaded &= 0xffffffff;
    }
    push(stack, loaded);
    return true;
}

fn enter_function(s: *const Store, vm: *Machine, fid: usize) bool {
    const f = s.funcs.items[fid];
    const argc = s.signatures.items[f.signature].argc;
    const base = vm.stack.items.len - argc;
    if (vm.frames.items.len >= 0x400 or base + f.nlocals > 0x40000) return false;
    vm.frames.append(.{ .pc = f.entry, .base = base, .fid = fid }) catch @panic("allocation failed");
    const locals = vm.stack.addManyAsSlice(f.nlocals - argc) catch @panic("allocation failed");
    @memset(locals, 0);
    return true;
}

pub fn wasm_execute(s: *Store, vm: *Machine, entry: usize) usize {
    vm.frames.clearRetainingCapacity();
    vm.result = .{ .ty = 0, .bits = 0 };
    if (!enter_function(s, vm, entry)) return 4;

    const stack = &vm.stack;
    var fuel: usize = 500_000_000;
    while (vm.frames.items.len != 0) {
        if (fuel == 0 or stack.items.len > 0x40000) return 4;
        fuel -= 1;
        // A call can reallocate the frame array. Reborrow the top each iteration.
        const frame = &vm.frames.items[vm.frames.items.len - 1];
        const ins = s.code.items[frame.pc];
        frame.pc += 1;
        const arg = ins.arg;
        switch (ins.opcode) {
            0 => return 3,
            4 => {
                if (stack.pop().? == 0) frame.pc = arg;
            },
            5 => frame.pc = arg,
            12...14 => {
                if (ins.opcode == 13 and stack.pop().? == 0) continue;
                // The final br_table entry is the default target.
                const target = if (ins.opcode == 14)
                    s.jumps.items[arg + @min(stack.pop().?, ins.aux)]
                else
                    arg;
                const label = s.labels.items[target];
                const keep: ?usize = if (label.result != 0) stack.pop().? else null;
                stack.shrinkRetainingCapacity(frame.base + s.funcs.items[frame.fid].nlocals + label.height);
                if (keep) |value| push(stack, value);
                frame.pc = label.dest;
            },
            15 => {
                const ty = s.signatures.items[s.funcs.items[frame.fid].signature].result;
                const bits = if (ty != 0) stack.pop().? else 0;
                stack.shrinkRetainingCapacity(frame.base);
                _ = vm.frames.pop().?;
                if (vm.frames.items.len == 0) {
                    vm.result = .{ .ty = ty, .bits = bits };
                    return 0;
                }
                if (ty != 0) push(stack, bits);
            },
            16, 17 => {
                var fid = arg;
                if (ins.opcode == 17) {
                    const table = s.tables.items[s.funcs.items[frame.fid].table - 1];
                    const index = stack.pop().?;
                    if (index >= table.size) return 3;
                    const element = s.elements.items[table.offset + index];
                    if (element == 0) return 3;
                    fid = element - 1;
                    if (!same_type(s, s.funcs.items[fid].signature, arg)) return 3;
                }
                if (!enter_function(s, vm, fid)) return 4;
            },
            26 => _ = stack.pop().?,
            27 => {
                const cond = stack.pop().?;
                const rhs = stack.pop().?;
                if (cond == 0) stack.items[stack.items.len - 1] = rhs;
            },
            32 => push(stack, stack.items[frame.base + arg]),
            33 => {
                const value = stack.pop().?;
                stack.items[frame.base + arg] = value;
            },
            34 => stack.items[frame.base + arg] = stack.getLast(),
            35 => push(stack, s.globals.items[arg].bits),
            36 => s.globals.items[arg].bits = stack.pop().?,
            40...62 => {
                const address = s.funcs.items[frame.fid].mem - 1;
                if (!access_memory(s, stack, address, ins)) return 3;
            },
            63 => push(stack, s.memories.items[s.funcs.items[frame.fid].mem - 1].size),
            64 => {
                const address = s.funcs.items[frame.fid].mem - 1;
                const top = &stack.items[stack.items.len - 1];
                top.* = grow_memory(s, address, top.*);
            },
            65...68 => push(stack, arg),
            else => {
                const rhs = if (ins.aux == 2) stack.pop().? else 0;
                const lhs = &stack.items[stack.items.len - 1];
                const num = wasm_numeric(ins.opcode, lhs.*, rhs);
                if (num.ty == 0) return 3;
                lhs.* = num.bits;
            },
        }
    }
    return 3;
}
