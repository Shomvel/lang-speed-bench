const std = @import("std");
const next_byte = @import("binary.zig").next_byte;
const complete = @import("binary.zig").complete;
const index32 = @import("binary.zig").index32;
const literal = @import("binary.zig").literal;
const scalar = @import("binary.zig").scalar;
const Reader = @import("model.zig").Reader;
const Signature = @import("model.zig").Signature;
const GlobalSlot = @import("model.zig").GlobalSlot;
const Instruction = @import("model.zig").Instruction;
const Label = @import("model.zig").Label;
const Control = @import("model.zig").Control;
const Module = @import("model.zig").Module;
const Store = @import("model.zig").Store;
const Checker = @import("model.zig").Checker;

pub fn numeric_signature(opcode: usize) usize {
    // High byte = input type, middle byte = operand count, low byte = output type.
    if ((opcode < 69 or opcode > 191)) {
        return 0;
    }
    if (opcode <= 102) {
        const ty: usize = (if (opcode <= 79) @as(usize, 127) else (if (opcode <= 90) @as(usize, 126) else (if (opcode <= 96) @as(usize, 125) else 124)));
        const arity: usize = (if ((opcode == 69 or opcode == 80)) @as(usize, 1) else 2);
        return (((ty << 16) | (arity << 8)) | 127);
    }
    if (opcode <= 166) {
        const ty: usize = (if (opcode <= 120) @as(usize, 127) else (if (opcode <= 138) @as(usize, 126) else (if (opcode <= 152) @as(usize, 125) else 124)));
        const unary: bool = (opcode <= 105 or (opcode >= 121 and opcode <= 123) or (opcode >= 139 and opcode <= 145) or (opcode >= 153 and opcode <= 159));
        return (((ty << 16) | ((if (unary) @as(usize, 1) else 2) << 8)) | ty);
    }
    const code: usize = (opcode - 167);
    switch (code) {
        0 => return ((@as(usize, 126) << 16) | 0x17f),
        1, 2, 21 => return ((@as(usize, 125) << 16) | 0x17f),
        3, 4 => return ((@as(usize, 124) << 16) | 0x17f),
        5, 6 => return ((@as(usize, 127) << 16) | 0x17e),
        7, 8 => return ((@as(usize, 125) << 16) | 0x17e),
        9, 10, 22 => return ((@as(usize, 124) << 16) | 0x17e),
        11, 12, 23 => return ((@as(usize, 127) << 16) | 0x17d),
        13, 14 => return ((@as(usize, 126) << 16) | 0x17d),
        15 => return ((@as(usize, 124) << 16) | 0x17d),
        16, 17 => return ((@as(usize, 127) << 16) | 0x17c),
        18, 19, 24 => return ((@as(usize, 126) << 16) | 0x17c),
        else => return ((@as(usize, 125) << 16) | 0x17c),
    }
}

pub fn memory_shape(opcode: usize) usize {
    // Low two bits: log2(width). Bit 2: sign extension. High byte: Wasm value type.
    switch (opcode) {
        40, 54 => return 0x7f02,
        41, 55 => return 0x7e03,
        42, 56 => return 0x7d02,
        43, 57 => return 0x7c03,
        44 => return 0x7f04,
        45, 58 => return 0x7f00,
        46 => return 0x7f05,
        47, 59 => return 0x7f01,
        48 => return 0x7e04,
        49, 60 => return 0x7e00,
        50 => return 0x7e05,
        51, 61 => return 0x7e01,
        52 => return 0x7e06,
        else => return 0x7e02,
    }
}

pub fn pop_type(c: *Checker) usize {
    // Zero is the unknown operand of an unreachable instruction sequence; 255 signals underflow.
    const frame: Control = c.control.items[(c.control.items.len - 1)];
    if (c.types.items.len == frame.height) {
        return (if (frame.dead) @as(usize, 0) else 255);
    }
    return c.types.pop().?;
}

pub fn expect(c: *Checker, wanted: usize) bool {
    const actual: usize = pop_type(c);
    return (actual == wanted or actual == 0);
}

pub fn diverge(c: *Checker) void {
    const i: usize = (c.control.items.len - 1);
    const height: usize = c.control.items[i].height;
    c.types.shrinkRetainingCapacity(height);
    c.control.items[i].dead = true;
}

pub fn open_block(a: std.mem.Allocator, c: *Checker, s: *Store, kind: usize, result: usize) void {
    const label_id: usize = s.labels.items.len;
    const target: usize = s.code.items.len;
    const height: usize = c.types.items.len;
    s.labels.append(a, Label{
        .dest = @intCast(target),
        .height = @intCast(height),
        .result = @intCast(if (kind == 3) @as(usize, 0) else result),
    }) catch @panic("allocation failed");
    c.control.append(a, Control{ .kind = kind, .label_id = label_id, .branch = target, .result = result, .height = height, .dead = false }) catch @panic("allocation failed");
    if (kind == 4) {
        s.code.append(a, Instruction{ .arg = 0, .aux = 0, .opcode = 4 }) catch @panic("allocation failed");
    }
}

pub fn close_block(a: std.mem.Allocator, c: *Checker, s: *Store, opcode: usize) bool {
    const idx: usize = (c.control.items.len - 1);
    const frame: Control = c.control.items[idx];
    if ((frame.result != 0 and !expect(c, frame.result))) {
        return false;
    }
    if (c.types.items.len != frame.height) {
        return false;
    }
    const pos: usize = s.code.items.len;
    if (opcode == 5) {
        if (frame.kind != 4) {
            return false;
        }
        s.code.items[frame.branch].arg = @intCast(pos + 1);
        s.code.append(a, Instruction{ .arg = 0, .aux = 0, .opcode = 5 }) catch @panic("allocation failed");
        c.control.items[idx] = Control{ .kind = 5, .label_id = frame.label_id, .branch = pos, .result = frame.result, .height = frame.height, .dead = false };
        return true;
    }
    if ((frame.kind == 4 and frame.result != 0)) {
        return false;
    }
    if ((frame.kind == 4 or frame.kind == 5)) {
        s.code.items[frame.branch].arg = @intCast(pos);
    }
    if (frame.kind != 3) {
        s.labels.items[frame.label_id].dest = @intCast(pos);
    }
    if (frame.kind == 0) {
        s.code.append(a, Instruction{ .arg = 0, .aux = 0, .opcode = 15 }) catch @panic("allocation failed");
    }
    c.control.shrinkRetainingCapacity(idx);
    if (frame.result != 0) {
        c.types.append(a, frame.result) catch @panic("allocation failed");
    }
    return true;
}

pub fn check_call(a: std.mem.Allocator, s: *const Store, c: *Checker, signature: usize) bool {
    const sig: Signature = s.signatures.items[signature];
    for (0..sig.argc) |i| {
        if (!expect(c, s.params.items[(((sig.params + sig.argc) - 1) - i)])) {
            return false;
        }
    }
    if (sig.result != 0) {
        c.types.append(a, sig.result) catch @panic("allocation failed");
    }
    return true;
}

pub fn branch(a: std.mem.Allocator, src: []const u8, rd: *Reader, s: *Store, c: *Checker, opcode: usize) bool {
    if ((opcode != 12 and !expect(c, 127))) {
        return false;
    }
    const n: usize = (if (opcode == 14) @as(usize, index32(src, rd)) else 0);
    if (n > (rd.limit - rd.p)) {
        return false;
    }
    const first: usize = s.jumps.items.len;
    var result: usize = 0;
    var label_id: usize = 0;
    for (0..(n + 1)) |i| {
        const depth: usize = index32(src, rd);
        if (depth >= c.control.items.len) {
            return false;
        }
        label_id = c.control.items[((c.control.items.len - 1) - depth)].label_id;
        const label_res: usize = s.labels.items[label_id].result;
        if ((i != 0 and result != label_res)) {
            return false;
        }
        result = label_res;
        if (opcode == 14) {
            s.jumps.append(a, label_id) catch @panic("allocation failed");
        }
    }
    if ((result != 0 and !expect(c, result))) {
        return false;
    }
    if (opcode == 13) {
        if (result != 0) {
            c.types.append(a, result) catch @panic("allocation failed");
        }
    } else {
        diverge(c);
    }
    s.code.append(a, Instruction{
        .arg = @intCast(if (opcode == 14) @as(usize, first) else label_id),
        .aux = @intCast(n),
        .opcode = @intCast(opcode),
    }) catch @panic("allocation failed");
    return true;
}

pub fn lower_body(a: std.mem.Allocator, src: []const u8, rd: *Reader, s: *Store, c: *Checker, m: *const Module, fid: usize) bool {
    // Validate with control and operand stacks while lowering structured targets to instruction indices.
    c.types.clearRetainingCapacity();
    c.control.clearRetainingCapacity();
    c.locals.clearRetainingCapacity();
    const sig: Signature = s.signatures.items[s.funcs.items[fid].signature];
    for (0..sig.argc) |i| {
        c.locals.append(a, s.params.items[(sig.params + i)]) catch @panic("allocation failed");
    }
    const groups: usize = index32(src, rd);
    if (groups > (rd.limit - rd.p)) {
        return false;
    }
    for (0..groups) |_| {
        const n: usize = index32(src, rd);
        const ty: usize = next_byte(src, rd);
        if ((!scalar(ty) or n > (0x10000 - c.locals.items.len))) {
            return false;
        }
        for (0..n) |_| {
            c.locals.append(a, ty) catch @panic("allocation failed");
        }
    }
    s.funcs.items[fid].nlocals = @intCast(c.locals.items.len);
    s.funcs.items[fid].entry = @intCast(s.code.items.len);
    open_block(a, c, s, 0, sig.result);
    while (c.control.items.len > 0) {
        const opcode: usize = next_byte(src, rd);
        if (rd.bad) {
            return false;
        }
        var arg: usize = 0;
        var aux: usize = 0;
        if (opcode == 0) {
            diverge(c);
        } else if (opcode == 1) {
            continue;
        } else if ((opcode >= 2 and opcode <= 4)) {
            if ((opcode == 4 and !expect(c, 127))) {
                return false;
            }
            const block_ty: usize = next_byte(src, rd);
            if ((block_ty != 64 and !scalar(block_ty))) {
                return false;
            }
            open_block(a, c, s, opcode, (if (block_ty == 64) @as(usize, 0) else block_ty));
            continue;
        } else if ((opcode == 5 or opcode == 11)) {
            if (!close_block(a, c, s, opcode)) {
                return false;
            }
            continue;
        } else if ((opcode >= 12 and opcode <= 14)) {
            if (!branch(a, src, rd, s, c, opcode)) {
                return false;
            }
            continue;
        } else if (opcode == 15) {
            if ((sig.result != 0 and !expect(c, sig.result))) {
                return false;
            }
            diverge(c);
        } else if (opcode == 16) {
            const ref_id: usize = (m.first_func + index32(src, rd));
            if (ref_id >= s.fnmap.items.len) {
                return false;
            }
            arg = s.fnmap.items[ref_id];
            if (!check_call(a, s, c, s.funcs.items[arg].signature)) {
                return false;
            }
        } else if (opcode == 17) {
            arg = (m.first_sig + index32(src, rd));
            if ((arg >= s.signatures.items.len or m.table == 0 or next_byte(src, rd) != 0)) {
                return false;
            }
            if ((!expect(c, 127) or !check_call(a, s, c, arg))) {
                return false;
            }
        } else if (opcode == 26) {
            if (pop_type(c) == 255) {
                return false;
            }
        } else if (opcode == 27) {
            if (!expect(c, 127)) {
                return false;
            }
            const rhs: usize = pop_type(c);
            const lhs: usize = pop_type(c);
            if ((lhs == 255 or rhs == 255 or (lhs != rhs and lhs != 0 and rhs != 0))) {
                return false;
            }
            c.types.append(a, (if (lhs != 0) @as(usize, lhs) else rhs)) catch @panic("allocation failed");
        } else if ((opcode >= 32 and opcode <= 34)) {
            arg = index32(src, rd);
            if (arg >= c.locals.items.len) {
                return false;
            }
            const ty: usize = c.locals.items[arg];
            if ((opcode != 32 and !expect(c, ty))) {
                return false;
            }
            if (opcode != 33) {
                c.types.append(a, ty) catch @panic("allocation failed");
            }
        } else if ((opcode == 35 or opcode == 36)) {
            const slot: usize = (m.first_global + index32(src, rd));
            if (slot >= s.glmap.items.len) {
                return false;
            }
            arg = s.glmap.items[slot];
            const glob: GlobalSlot = s.globals.items[arg];
            if (opcode == 35) {
                c.types.append(a, glob.ty) catch @panic("allocation failed");
            } else if ((glob.writable == 0 or !expect(c, glob.ty))) {
                return false;
            }
        } else if ((opcode >= 40 and opcode <= 62)) {
            aux = memory_shape(opcode);
            if ((m.mem == 0 or index32(src, rd) > (aux & 3))) {
                return false;
            }
            arg = index32(src, rd);
            if ((opcode >= 54 and !expect(c, (aux >> 8)))) {
                return false;
            }
            if (!expect(c, 127)) {
                return false;
            }
            if (opcode < 54) {
                c.types.append(a, (aux >> 8)) catch @panic("allocation failed");
            }
        } else if ((opcode == 63 or opcode == 64)) {
            if ((m.mem == 0 or next_byte(src, rd) != 0)) {
                return false;
            }
            if ((opcode == 64 and !expect(c, 127))) {
                return false;
            }
            c.types.append(a, 127) catch @panic("allocation failed");
        } else if ((opcode >= 65 and opcode <= 68)) {
            arg = literal(src, rd, opcode);
            c.types.append(a, (192 - opcode)) catch @panic("allocation failed");
        } else {
            const shape: usize = numeric_signature(opcode);
            if (shape == 0) {
                return false;
            }
            aux = ((shape >> 8) & 255);
            if ((aux == 2 and !expect(c, (shape >> 16)))) {
                return false;
            }
            if (!expect(c, (shape >> 16))) {
                return false;
            }
            c.types.append(a, (shape & 255)) catch @panic("allocation failed");
        }
        s.code.append(a, Instruction{
            .arg = @intCast(arg),
            .aux = @intCast(aux),
            .opcode = @intCast(opcode),
        }) catch @panic("allocation failed");
    }
    return complete(rd);
}
