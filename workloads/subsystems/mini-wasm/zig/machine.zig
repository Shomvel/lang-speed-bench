const same_type = @import("binary.zig").same_type;
const wasm_numeric = @import("numeric.zig").wasm_numeric;
const Function = @import("model.zig").Function;
const Region = @import("model.zig").Region;
const Instruction = @import("model.zig").Instruction;
const Label = @import("model.zig").Label;
const Frame = @import("model.zig").Frame;
const Value = @import("model.zig").Value;
const Store = @import("model.zig").Store;
const Machine = @import("model.zig").Machine;
const grow_bytes = @import("model.zig").grow_bytes;

pub fn grow_memory(s: *Store, address: usize, delta: usize) usize {
    const reg: Region = s.memories.items[address];
    if (delta == 0) {
        return reg.size;
    }
    if (((reg.size + delta) > reg.maximum or (reg.size + delta) > 0x10000)) {
        return 0xffffffff;
    }
    const size: usize = (reg.size * 0x10000);
    const base: usize = (if ((reg.offset + size) == s.bytes.items.len) @as(usize, reg.offset) else s.bytes.items.len);
    const end_pos: usize = ((base + size) + (delta * 0x10000));
    if (end_pos > 0x10000000) {
        return 0xffffffff;
    }
    grow_bytes(&s.bytes, end_pos);
    if (base != reg.offset) {
        for (0..size) |i| {
            s.bytes.items[(base + i)] = s.bytes.items[(reg.offset + i)];
        }
    }
    s.memories.items[address] = Region{ .offset = base, .size = (reg.size + delta), .maximum = reg.maximum };
    return reg.size;
}

pub fn access_memory(s: *Store, vm: *Machine, address: usize, ins: Instruction) bool {
    const mem: Region = s.memories.items[address];
    const writing: bool = ins.opcode >= 54;
    const width: usize = (@as(usize, 1) << @intCast((ins.aux & 3)));
    var value: usize = (if (writing) @as(usize, vm.stack.pop().?) else 0);
    const offset: usize = ((vm.stack.pop().? & 0xffffffff) + ins.arg);
    if ((offset + width) > (mem.size * 0x10000)) {
        return false;
    }
    const p: usize = (mem.offset + offset);
    if (writing) {
        for (0..width) |i| {
            s.bytes.items[(p + i)] = @as(u8, @truncate((value >> @intCast((i * 8)))));
        }
    } else {
        for (0..width) |i| {
            value |= (@as(usize, s.bytes.items[(p + i)]) << @intCast((i * 8)));
        }
        if (((ins.aux & 4) != 0 and (value & (@as(usize, 1) << @intCast(((width * 8) - 1)))) != 0)) {
            value |= (@as(usize, 0xffffffffffffffff) << @intCast((width * 8)));
            if ((ins.aux >> 8) == 127) {
                value &= 0xffffffff;
            }
        }
        vm.stack.append(value) catch @panic("allocation failed");
    }
    return true;
}

pub fn enter_function(s: *const Store, vm: *Machine, fid: usize) bool {
    const f: Function = s.funcs.items[fid];
    const argc: usize = s.signatures.items[f.signature].argc;
    const base: usize = (vm.stack.items.len - argc);
    if ((vm.frames.items.len >= 0x400 or (base + f.nlocals) > 0x40000)) {
        return false;
    }
    vm.frames.append(Frame{ .pc = f.entry, .base = base, .fid = fid }) catch @panic("allocation failed");
    for (argc..f.nlocals) |_| {
        vm.stack.append(0) catch @panic("allocation failed");
    }
    return true;
}

pub fn wasm_execute(s: *Store, vm: *Machine, entry: usize) usize {
    // Each call frame names its locals in the same flat array as its operand stack.
    vm.frames.clearRetainingCapacity();
    vm.result = Value{ .ty = 0, .bits = 0 };
    if (!enter_function(s, vm, entry)) {
        return 4;
    }
    var fuel: usize = 0x1dcd6500;
    while (vm.frames.items.len > 0) {
        if ((fuel == 0 or vm.stack.items.len > 0x40000)) {
            return 4;
        }
        fuel -= 1;
        const depth: usize = (vm.frames.items.len - 1);
        const frame: Frame = vm.frames.items[depth];
        const ins: Instruction = s.code.items[frame.pc];
        vm.frames.items[depth].pc += 1;
        const opcode: usize = ins.opcode;
        var arg: usize = ins.arg;
        if (opcode == 0) {
            return 3;
        } else if ((opcode == 4 or opcode == 5)) {
            if ((opcode == 5 or vm.stack.pop().? == 0)) {
                vm.frames.items[depth].pc = arg;
            }
        } else if ((opcode >= 12 and opcode <= 14)) {
            if ((opcode == 13 and vm.stack.pop().? == 0)) {
                continue;
            }
            if (opcode == 14) {
                const selector: usize = vm.stack.pop().?;
                arg = s.jumps.items[(arg + (if (selector < ins.aux) @as(usize, selector) else ins.aux))];
            }
            const label_id: Label = s.labels.items[arg];
            const keep: usize = (if (label_id.result != 0) @as(usize, vm.stack.pop().?) else 0);
            vm.stack.shrinkRetainingCapacity(((frame.base + s.funcs.items[frame.fid].nlocals) + label_id.height));
            if (label_id.result != 0) {
                vm.stack.append(keep) catch @panic("allocation failed");
            }
            vm.frames.items[depth].pc = label_id.dest;
        } else if (opcode == 15) {
            const ty: usize = s.signatures.items[s.funcs.items[frame.fid].signature].result;
            const result: usize = (if (ty != 0) @as(usize, vm.stack.pop().?) else 0);
            vm.stack.shrinkRetainingCapacity(frame.base);
            vm.frames.shrinkRetainingCapacity(depth);
            if (depth == 0) {
                vm.result = Value{ .ty = ty, .bits = result };
                return 0;
            }
            if (ty != 0) {
                vm.stack.append(result) catch @panic("allocation failed");
            }
        } else if ((opcode == 16 or opcode == 17)) {
            var fid: usize = arg;
            if (opcode == 17) {
                const tab: Region = s.tables.items[(s.funcs.items[frame.fid].table - 1)];
                const idx: usize = vm.stack.pop().?;
                if ((idx >= tab.size or s.elements.items[(tab.offset + idx)] == 0)) {
                    return 3;
                }
                fid = (s.elements.items[(tab.offset + idx)] - 1);
                if (!same_type(s, s.funcs.items[fid].signature, arg)) {
                    return 3;
                }
            }
            if (!enter_function(s, vm, fid)) {
                return 4;
            }
        } else if (opcode == 26) {
            _ = vm.stack.pop().?;
        } else if (opcode == 27) {
            const test_v: usize = vm.stack.pop().?;
            const rhs: usize = vm.stack.pop().?;
            const lhs: usize = vm.stack.pop().?;
            vm.stack.append((if (test_v != 0) @as(usize, lhs) else rhs)) catch @panic("allocation failed");
        } else if (opcode == 32) {
            const local_v: usize = vm.stack.items[(frame.base + arg)];
            vm.stack.append(local_v) catch @panic("allocation failed");
        } else if (opcode == 33) {
            const value: usize = vm.stack.pop().?;
            vm.stack.items[(frame.base + arg)] = value;
        } else if (opcode == 34) {
            const value: usize = vm.stack.items[(vm.stack.items.len - 1)];
            vm.stack.items[(frame.base + arg)] = value;
        } else if (opcode == 35) {
            vm.stack.append(s.globals.items[arg].bits) catch @panic("allocation failed");
        } else if (opcode == 36) {
            s.globals.items[arg].bits = vm.stack.pop().?;
        } else if ((opcode >= 40 and opcode <= 62)) {
            const address: usize = (s.funcs.items[frame.fid].mem - 1);
            if (!access_memory(s, vm, address, ins)) {
                return 3;
            }
        } else if (opcode == 63) {
            vm.stack.append(s.memories.items[(s.funcs.items[frame.fid].mem - 1)].size) catch @panic("allocation failed");
        } else if (opcode == 64) {
            const address: usize = (s.funcs.items[frame.fid].mem - 1);
            const delta: usize = vm.stack.pop().?;
            const pages: usize = grow_memory(s, address, delta);
            vm.stack.append(pages) catch @panic("allocation failed");
        } else if ((opcode >= 65 and opcode <= 68)) {
            vm.stack.append(arg) catch @panic("allocation failed");
        } else {
            const rhs: usize = (if (ins.aux == 2) @as(usize, vm.stack.pop().?) else 0);
            const lhs: usize = vm.stack.pop().?;
            const num: Value = wasm_numeric(opcode, lhs, rhs);
            if (num.ty == 0) {
                return 3;
            }
            vm.stack.append(num.bits) catch @panic("allocation failed");
        }
    }
    return 3;
}
