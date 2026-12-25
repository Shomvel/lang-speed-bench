const std = @import("std");
const next_byte = @import("binary.zig").next_byte;
const fixed = @import("binary.zig").fixed;
const section = @import("binary.zig").section;
const complete = @import("binary.zig").complete;
const index32 = @import("binary.zig").index32;
const read_name = @import("binary.zig").read_name;
const equal_name = @import("binary.zig").equal_name;
const literal = @import("binary.zig").literal;
const scalar = @import("binary.zig").scalar;
const same_type = @import("binary.zig").same_type;
const resolve = @import("binary.zig").resolve;
const lower_body = @import("validate.zig").lower_body;
const wasm_execute = @import("machine.zig").wasm_execute;
const Reader = @import("model.zig").Reader;
const Name = @import("model.zig").Name;
const Signature = @import("model.zig").Signature;
const Function = @import("model.zig").Function;
const GlobalSlot = @import("model.zig").GlobalSlot;
const Region = @import("model.zig").Region;
const Export = @import("model.zig").Export;
const Chunk = @import("model.zig").Chunk;
const Module = @import("model.zig").Module;
const Store = @import("model.zig").Store;
const Checker = @import("model.zig").Checker;
const Machine = @import("model.zig").Machine;
const grow_bytes = @import("model.zig").grow_bytes;

pub fn read_type(a: std.mem.Allocator, src: []const u8, rd: *Reader, s: *Store) bool {
    if (next_byte(src, rd) != 96) {
        return false;
    }
    const start: usize = s.params.items.len;
    const n: usize = index32(src, rd);
    if ((n > 0x10000 or n > (rd.limit - rd.p))) {
        return false;
    }
    for (0..n) |_| {
        const ty: usize = next_byte(src, rd);
        if (!scalar(ty)) {
            return false;
        }
        s.params.append(a, ty) catch @panic("allocation failed");
    }
    const arity: usize = index32(src, rd);
    var out_ty: usize = 0;
    if (arity == 1) {
        out_ty = next_byte(src, rd);
        if (!scalar(out_ty)) {
            return false;
        }
    } else if (arity != 0) {
        return false;
    }
    s.signatures.append(a, Signature{ .params = start, .argc = n, .result = out_ty }) catch @panic("allocation failed");
    return !rd.bad;
}

pub fn initializer(src: []const u8, rd: *Reader, s: *const Store, m: *const Module, ty: usize) usize {
    const opcode: usize = next_byte(src, rd);
    var bits: usize = 0;
    if (opcode == 35) {
        const idx: usize = index32(src, rd);
        if (idx >= m.imported_globals) {
            rd.bad = true;
            return 0;
        }
        const glob: GlobalSlot = s.globals.items[s.glmap.items[(m.first_global + idx)]];
        if ((glob.ty != ty or glob.writable != 0)) {
            rd.bad = true;
        }
        bits = @intCast(glob.bits);
    } else if (opcode == (192 - ty)) {
        bits = literal(src, rd, opcode);
    } else {
        rd.bad = true;
    }
    if (next_byte(src, rd) != 11) {
        rd.bad = true;
    }
    return bits;
}

pub fn read_region(a: std.mem.Allocator, src: []const u8, rd: *Reader, s: *Store, m: *Module, kind: usize, importing: bool, address: usize) usize {
    // Memory and table handles are one-based, leaving zero for absence.
    const is_mem: bool = kind == 2;
    if (((is_mem and m.mem != 0) or (!is_mem and m.table != 0))) {
        return 1;
    }
    if ((!is_mem and next_byte(src, rd) != 112)) {
        return 1;
    }
    const flag: usize = next_byte(src, rd);
    const low: usize = index32(src, rd);
    const high: usize = (if (flag == 1) @as(usize, index32(src, rd)) else 0x100000000);
    if ((rd.bad or flag > 1 or low > high or (is_mem and (low > 0x10000 or (flag == 1 and high > 0x10000))))) {
        return 1;
    }
    if ((importing and address == 0)) {
        m.unlinked = true;
        if (is_mem) {
            s.memories.append(a, Region{ .offset = 0, .size = low, .maximum = high }) catch @panic("allocation failed");
            m.mem = s.memories.items.len;
        } else {
            s.tables.append(a, Region{ .offset = 0, .size = low, .maximum = high }) catch @panic("allocation failed");
            m.table = s.tables.items.len;
        }
    } else if (importing) {
        const reg: Region = (if (is_mem) s.memories.items[(address - 1)] else s.tables.items[(address - 1)]);
        if ((reg.size < low or reg.maximum > high)) {
            m.unlinked = true;
        }
        if (is_mem) {
            m.mem = address;
        } else {
            m.table = address;
        }
    } else if (is_mem) {
        if ((s.bytes.items.len + (low * 0x10000)) > 0x10000000) {
            return 4;
        }
        const first: usize = s.bytes.items.len;
        s.memories.append(a, Region{ .offset = first, .size = low, .maximum = high }) catch @panic("allocation failed");
        grow_bytes(a, &s.bytes, (first + (low * 0x10000)));
        m.mem = s.memories.items.len;
    } else {
        if ((s.elements.items.len + low) > 0x100000) {
            return 4;
        }
        const first: usize = s.elements.items.len;
        s.tables.append(a, Region{ .offset = first, .size = low, .maximum = high }) catch @panic("allocation failed");
        for (0..low) |_| {
            s.elements.append(a, 0) catch @panic("allocation failed");
        }
        m.table = s.tables.items.len;
    }
    return 0;
}

pub fn read_import(a: std.mem.Allocator, src: []const u8, rd: *Reader, s: *Store, m: *Module) usize {
    const owner: Name = read_name(src, rd, false);
    const key_name: Name = read_name(src, rd, false);
    const kind: usize = next_byte(src, rd);
    if ((rd.bad or kind > 3)) {
        return 1;
    }
    const idx: usize = resolve(src, s, owner, key_name);
    // An unresolved import still has a declared type. Validate the whole module before reporting link errors.
    const found: bool = (idx < s.exports.items.len and s.exports.items[idx].kind == kind);
    var address: usize = (if (found) @as(usize, s.exports.items[idx].address) else 0);
    if (kind == 0) {
        const signature: usize = (m.first_sig + index32(src, rd));
        if (signature >= s.signatures.items.len) {
            return 1;
        }
        if ((!found or !same_type(s, signature, s.funcs.items[address].signature))) {
            m.unlinked = true;
            address = s.funcs.items.len;
            s.funcs.append(a, Function{ .signature = @intCast(signature), .entry = 0, .nlocals = 0, .mem = 0, .table = 0 }) catch @panic("allocation failed");
        }
        s.fnmap.append(a, address) catch @panic("allocation failed");
        m.imported_funcs += 1;
    } else if (kind == 3) {
        const ty: usize = next_byte(src, rd);
        const writable: usize = next_byte(src, rd);
        if ((!scalar(ty) or writable > 1)) {
            return 1;
        }
        if ((!found or ty != s.globals.items[address].ty or writable != s.globals.items[address].writable)) {
            m.unlinked = true;
            address = s.globals.items.len;
            s.globals.append(a, GlobalSlot{ .ty = ty, .writable = writable, .bits = 0 }) catch @panic("allocation failed");
        }
        s.glmap.append(a, address) catch @panic("allocation failed");
        m.imported_globals += 1;
    } else {
        return read_region(a, src, rd, s, m, kind, true, address);
    }
    return 0;
}

pub fn read_export(a: std.mem.Allocator, src: []const u8, rd: *Reader, s: *Store, m: *const Module) bool {
    const key: Name = read_name(src, rd, false);
    const kind: usize = next_byte(src, rd);
    const idx: usize = index32(src, rd);
    for (m.first_export..s.exports.items.len) |i| {
        if (equal_name(src, key, s.exports.items[i].key_name)) {
            return false;
        }
    }
    var address: usize = 0;
    if ((kind == 0 and (m.first_func + idx) < s.fnmap.items.len)) {
        address = s.fnmap.items[(m.first_func + idx)];
    } else if ((kind == 3 and (m.first_global + idx) < s.glmap.items.len)) {
        address = s.glmap.items[(m.first_global + idx)];
    } else if ((kind == 1 and idx == 0 and m.table != 0)) {
        address = m.table;
    } else if ((kind == 2 and idx == 0 and m.mem != 0)) {
        address = m.mem;
    } else {
        return false;
    }
    s.exports.append(a, Export{ .record = m.id, .key_name = key, .kind = kind, .address = address }) catch @panic("allocation failed");
    return !rd.bad;
}

pub fn read_segment(a: std.mem.Allocator, src: []const u8, rd: *Reader, s: *Store, m: *Module, kind: usize) usize {
    if ((index32(src, rd) != 0 or (kind == 9 and m.table == 0) or (kind == 11 and m.mem == 0))) {
        return 1;
    }
    const offset: usize = initializer(src, rd, s, m, 127);
    const n: usize = index32(src, rd);
    if ((rd.bad or n > (rd.limit - rd.p))) {
        return 1;
    }
    if (kind == 9) {
        const first: usize = s.init_elems.items.len;
        for (0..n) |_| {
            const j: usize = (m.first_func + index32(src, rd));
            if (j >= s.fnmap.items.len) {
                return 1;
            }
            s.init_elems.append(a, (s.fnmap.items[j] + 1)) catch @panic("allocation failed");
        }
        const tab: Region = s.tables.items[(m.table - 1)];
        if ((offset + n) > tab.size) {
            m.unlinked = true;
        }
        s.chunks.append(a, Chunk{ .kind = 9, .offset = (tab.offset + offset), .source = first, .size = n }) catch @panic("allocation failed");
    } else {
        const mem: Region = s.memories.items[(m.mem - 1)];
        if ((offset + n) > (mem.size * 0x10000)) {
            m.unlinked = true;
        }
        s.chunks.append(a, Chunk{ .kind = 11, .offset = (mem.offset + offset), .source = rd.p, .size = n }) catch @panic("allocation failed");
        rd.p += n;
    }
    return 0;
}

pub fn read_section(a: std.mem.Allocator, src: []const u8, rd: *Reader, s: *Store, c: *Checker, m: *Module, kind: usize) usize {
    if (kind == 0) {
        _ = read_name(src, rd, false);
        rd.p = rd.limit;
        return 0;
    }
    if (kind == 8) {
        const idx: usize = (m.first_func + index32(src, rd));
        if (idx >= s.fnmap.items.len) {
            return 1;
        }
        const fid: usize = s.fnmap.items[idx];
        const sig: Signature = s.signatures.items[s.funcs.items[fid].signature];
        if ((sig.argc != 0 or sig.result != 0)) {
            return 1;
        }
        m.start = (fid + 1);
        return 0;
    }
    const entries: usize = index32(src, rd);
    if ((entries > (rd.limit - rd.p) or (kind == 10 and entries != m.defined))) {
        return 1;
    }
    for (0..entries) |_| {
        if (kind == 1) {
            if (!read_type(a, src, rd, s)) {
                return 1;
            }
        } else if (kind == 2) {
            const status: usize = read_import(a, src, rd, s, m);
            if (status != 0) {
                return status;
            }
        } else if (kind == 3) {
            const signature: usize = (m.first_sig + index32(src, rd));
            if (signature >= s.signatures.items.len) {
                return 1;
            }
            s.fnmap.append(a, s.funcs.items.len) catch @panic("allocation failed");
            s.funcs.append(a, Function{ .signature = @intCast(signature), .entry = 0, .nlocals = 0, .mem = 0, .table = 0 }) catch @panic("allocation failed");
            m.defined += 1;
        } else if ((kind == 4 or kind == 5)) {
            const status: usize = read_region(a, src, rd, s, m, (kind - 3), false, 0);
            if (status != 0) {
                return status;
            }
        } else if (kind == 6) {
            const ty: usize = next_byte(src, rd);
            const writable: usize = next_byte(src, rd);
            if ((writable > 1 or !scalar(ty))) {
                return 1;
            }
            const bits: usize = initializer(src, rd, s, m, ty);
            s.glmap.append(a, s.globals.items.len) catch @panic("allocation failed");
            s.globals.append(a, GlobalSlot{ .ty = ty, .writable = writable, .bits = @intCast(bits) }) catch @panic("allocation failed");
        } else if (kind == 7) {
            if (!read_export(a, src, rd, s, m)) {
                return 1;
            }
        } else if ((kind == 9 or kind == 11)) {
            const status: usize = read_segment(a, src, rd, s, m, kind);
            if (status != 0) {
                return status;
            }
        } else if (kind == 10) {
            const size: usize = index32(src, rd);
            var body: Reader = section(rd, size);
            const fid: usize = s.fnmap.items[((m.first_func + m.imported_funcs) + m.bodies)];
            s.funcs.items[fid].mem = @intCast(m.mem);
            s.funcs.items[fid].table = @intCast(m.table);
            if (!lower_body(a, src, &body, s, c, m, fid)) {
                return 1;
            }
            m.bodies += 1;
        }
        if (rd.bad) {
            return 1;
        }
    }
    return 0;
}

pub fn instantiate(a: std.mem.Allocator, src: []const u8, rd: *Reader, s: *Store, c: *Checker, vm: *Machine, mod_id: usize) usize {
    if ((fixed(src, rd, 4) != 0x6d736100 or fixed(src, rd, 4) != 1)) {
        return 1;
    }
    var m: Module = Module{ .id = mod_id, .first_sig = s.signatures.items.len, .first_func = s.fnmap.items.len, .first_global = s.glmap.items.len, .first_export = s.exports.items.len, .imported_funcs = 0, .imported_globals = 0, .mem = 0, .table = 0, .start = 0, .defined = 0, .bodies = 0, .unlinked = false };
    s.init_elems.clearRetainingCapacity();
    s.chunks.clearRetainingCapacity();
    var last: usize = 0;
    while (rd.p < rd.limit) {
        const kind: usize = next_byte(src, rd);
        const size: usize = index32(src, rd);
        var part: Reader = section(rd, size);
        if ((rd.bad or kind > 11 or (kind != 0 and kind <= last))) {
            return 1;
        }
        if (kind != 0) {
            last = kind;
        }
        const status: usize = read_section(a, src, &part, s, c, &m, kind);
        if (status != 0) {
            return status;
        }
        if (!complete(&part)) {
            return 1;
        }
    }
    if ((!complete(rd) or m.defined != m.bodies)) {
        return 1;
    }
    if (m.unlinked) {
        return 2;
    }
    // Check all active segments before touching a shared imported table or memory.
    for (0..s.chunks.items.len) |i| {
        const chunk: Chunk = s.chunks.items[i];
        for (0..chunk.size) |k| {
            if (chunk.kind == 9) {
                s.elements.items[(chunk.offset + k)] = s.init_elems.items[(chunk.source + k)];
            } else {
                s.bytes.items[(chunk.offset + k)] = src[(chunk.source + k)];
            }
        }
    }
    if (m.start != 0) {
        vm.stack.clearRetainingCapacity();
        return wasm_execute(a, s, vm, (m.start - 1));
    }
    return 0;
}
