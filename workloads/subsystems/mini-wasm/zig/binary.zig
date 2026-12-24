const Reader = @import("model.zig").Reader;
const Name = @import("model.zig").Name;
const Signature = @import("model.zig").Signature;
const Export = @import("model.zig").Export;
const Binding = @import("model.zig").Binding;
const Store = @import("model.zig").Store;

pub fn next_byte(src: []const u8, rd: *Reader) usize {
    if (rd.p >= rd.limit) {
        rd.bad = true;
        return 0;
    }
    const v: usize = @as(usize, src[rd.p]);
    rd.p += 1;
    return v;
}

pub fn fixed(src: []const u8, rd: *Reader, size: usize) usize {
    var bits: usize = 0;
    for (0..size) |i| {
        bits |= (next_byte(src, rd) << @intCast((8 * i)));
    }
    return bits;
}

pub fn section(rd: *Reader, size: usize) Reader {
    if (size > (rd.limit - rd.p)) {
        rd.bad = true;
        return Reader{ .p = rd.p, .limit = rd.p, .bad = true };
    }
    const part: Reader = Reader{ .p = rd.p, .limit = (rd.p + size), .bad = rd.bad };
    rd.p += size;
    return part;
}

pub fn complete(rd: *const Reader) bool {
    return (!rd.bad and rd.p == rd.limit);
}

pub fn leb(src: []const u8, rd: *Reader, width: usize, signed_leb: bool) usize {
    // Non-minimal LEB is legal. The unused high bits of the final byte must be sign or zero extension.
    var value: usize = 0;
    var shift: usize = 0;
    while (shift < width) {
        const octet: usize = next_byte(src, rd);
        const part: usize = (octet & 127);
        const remaining: usize = (width - shift);
        if (remaining < 7) {
            const top: usize = (@as(usize, 1) << @intCast((remaining - 1)));
            if (((signed_leb and part >= top and part < (128 - top)) or (!signed_leb and part >= (top * 2)))) {
                rd.bad = true;
                return 0;
            }
        }
        value |= (part << @intCast(shift));
        shift += 7;
        if (octet < 128) {
            if ((signed_leb and (part & 64) != 0 and shift < width)) {
                value |= (@as(usize, 0xffffffffffffffff) << @intCast(shift));
            }
            if (width == 32) {
                value &= 0xffffffff;
            }
            return value;
        }
    }
    rd.bad = true;
    return 0;
}

pub fn index32(src: []const u8, rd: *Reader) usize {
    return leb(src, rd, 32, false);
}

pub fn valid_utf8(src: []const u8, key_name: Name) bool {
    var i: usize = key_name.offset;
    const end_pos: usize = (i + key_name.size);
    while (i < end_pos) {
        const lead: usize = @as(usize, src[i]);
        i += 1;
        if (lead < 128) {
            continue;
        }
        if ((lead < 194 or lead > 244)) {
            return false;
        }
        const rest: usize = (if (lead < 224) @as(usize, 1) else (if (lead < 240) @as(usize, 2) else 3));
        if (rest > (end_pos - i)) {
            return false;
        }
        const head: usize = @as(usize, src[i]);
        if (((lead == 224 and head < 160) or (lead == 237 and head >= 160))) {
            return false;
        }
        if (((lead == 240 and head < 144) or (lead == 244 and head >= 144))) {
            return false;
        }
        for (0..rest) |_| {
            if ((@as(usize, src[i]) & 192) != 128) {
                return false;
            }
            i += 1;
        }
    }
    return true;
}

pub fn read_name(src: []const u8, rd: *Reader, script: bool) Name {
    const n: usize = (if (script) @as(usize, fixed(src, rd, 4)) else index32(src, rd));
    const part: Reader = section(rd, n);
    const key: Name = Name{ .offset = part.p, .size = (part.limit - part.p) };
    if (!valid_utf8(src, key)) {
        rd.bad = true;
    }
    return key;
}

pub fn equal_name(src: []const u8, a: Name, b: Name) bool {
    if (a.size != b.size) {
        return false;
    }
    for (0..a.size) |i| {
        if (src[(a.offset + i)] != src[(b.offset + i)]) {
            return false;
        }
    }
    return true;
}

pub fn literal(src: []const u8, rd: *Reader, opcode: usize) usize {
    if (opcode == 65) {
        return leb(src, rd, 32, true);
    }
    if (opcode == 66) {
        return leb(src, rd, 64, true);
    }
    return fixed(src, rd, (if (opcode == 67) @as(usize, 4) else 8));
}

pub fn scalar(ty: usize) bool {
    return (ty >= 124 and ty <= 127);
}

pub fn same_type(s: *const Store, left: usize, right: usize) bool {
    const a: Signature = s.signatures.items[left];
    const b: Signature = s.signatures.items[right];
    if ((a.argc != b.argc or a.result != b.result)) {
        return false;
    }
    for (0..a.argc) |i| {
        if (s.params.items[(a.params + i)] != s.params.items[(b.params + i)]) {
            return false;
        }
    }
    return true;
}

pub fn find_export(src: []const u8, s: *const Store, mod_id: usize, key_name: Name) usize {
    for (0..s.exports.items.len) |i| {
        const item: Export = s.exports.items[i];
        if ((item.record == mod_id and equal_name(src, item.key_name, key_name))) {
            return i;
        }
    }
    return s.exports.items.len;
}

pub fn resolve(src: []const u8, s: *const Store, owner: Name, key_name: Name) usize {
    var n: usize = s.bindings.items.len;
    while (n > 0) {
        n -= 1;
        const entry: Binding = s.bindings.items[n];
        if (equal_name(src, entry.reg_name, owner)) {
            return find_export(src, s, entry.record, key_name);
        }
    }
    return s.exports.items.len;
}
