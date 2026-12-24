const std = @import("std");
const Value = @import("model.zig").Value;

fn as_float32(x: usize) f32 {
    return @bitCast(@as(u32, @truncate(x)));
}
fn float_bits32(x: f32) usize {
    if (std.math.isNan(x)) return 0x7fc00000;
    return @as(u32, @bitCast(x));
}

fn as_float64(x: usize) f64 {
    return @bitCast(@as(u64, x));
}
fn float_bits64(x: f64) usize {
    if (std.math.isNan(x)) return 0x7ff8000000000000;
    return @as(u64, @bitCast(x));
}

fn to_integer(value: f64, signed_value: bool, wide: bool) Value {
    const x = @trunc(value);
    const bound: f64 = if (wide) 9223372036854775808.0 else 2147483648.0;
    const low = if (signed_value) -bound else 0.0;
    const high = if (signed_value) bound else 2.0 * bound;
    if (!(x >= low and x < high)) return .{ .ty = 0, .bits = 0 };
    const bits: usize = if (signed_value) @bitCast(@as(i64, @intFromFloat(x))) else @intFromFloat(x);
    return .{ .ty = 1, .bits = if (wide) bits else bits & 0xffffffff };
}

pub fn divide_int(lhs: usize, rhs: usize, width: usize, sign: bool, rem: bool) Value {
    if (rhs == 0) {
        return Value{ .ty = 0, .bits = 0 };
    }
    const top: usize = (@as(usize, 1) << @intCast((width - 1)));
    const mask: usize = (top | (top - 1));
    if ((sign and !rem and lhs == top and rhs == mask)) {
        return Value{ .ty = 0, .bits = 0 };
    }
    const neg_a: bool = (sign and lhs >= top);
    const neg_b: bool = (sign and rhs >= top);
    const a: usize = (if (neg_a) @as(usize, ((mask - lhs) + 1)) else lhs);
    const b: usize = (if (neg_b) @as(usize, ((mask - rhs) + 1)) else rhs);
    var value: usize = (if (rem) @as(usize, (a % b)) else (a / b));
    if ((value != 0 and (if (rem) neg_a else neg_a != neg_b))) {
        value = ((mask - value) + 1);
    }
    return Value{ .ty = 1, .bits = value };
}

pub fn shift_signed(lhs: usize, rhs: usize, width: usize) usize {
    const shift: usize = (rhs & (width - 1));
    const top: usize = (@as(usize, 1) << @intCast((width - 1)));
    const mask: usize = (top | (top - 1));
    if (lhs >= top) {
        return (mask ^ ((lhs ^ mask) >> @intCast(shift)));
    }
    return (lhs >> @intCast(shift));
}

pub fn rotate(lhs: usize, rhs: usize, width: usize) usize {
    const shift: usize = (rhs & (width - 1));
    if (shift == 0) {
        return lhs;
    }
    const mask: usize = (if (width == 32) @as(usize, 0xffffffff) else 0xffffffffffffffff);
    return (((lhs << @intCast(shift)) | (lhs >> @intCast((width - shift)))) & mask);
}

pub fn count_bits(value: usize, width: usize, operation: usize) usize {
    var n: usize = 0;
    for (0..width) |i| {
        const shift: usize = (if (operation == 0) @as(usize, ((width - i) - 1)) else i);
        const bit: usize = ((value >> @intCast(shift)) & 1);
        if (operation == 2) {
            n += bit;
        } else if (bit != 0) {
            return i;
        } else {
            n += 1;
        }
    }
    return n;
}

pub fn nearest(bits: usize, fraction: usize, exponent: usize) usize {
    // Round the significand to nearest, ties to even; retain the sign of a zero result.
    const bias: usize = ((@as(usize, 1) << @intCast((exponent - 1))) - 1);
    const sign: usize = (@as(usize, 1) << @intCast((fraction + exponent)));
    const magnitude: usize = (bits & (sign - 1));
    const exp: usize = (magnitude >> @intCast(fraction));
    if (exp > (2 * bias)) {
        if ((magnitude & ((@as(usize, 1) << @intCast(fraction)) - 1)) != 0) {
            return (if (fraction == 23) @as(usize, 0x7fc00000) else 0x7ff8000000000000);
        }
        return bits;
    }
    if (exp >= (bias + fraction)) {
        return bits;
    }
    if (exp < bias) {
        if (magnitude <= ((bias - 1) << @intCast(fraction))) {
            return (bits & sign);
        }
        return ((bits & sign) | (bias << @intCast(fraction)));
    }
    const unit: usize = (@as(usize, 1) << @intCast(((bias + fraction) - exp)));
    const tail: usize = (bits & (unit - 1));
    var integral: usize = (bits - tail);
    if ((tail > (unit / 2) or (tail == (unit / 2) and (integral & unit) != 0))) {
        integral += unit;
    }
    return integral;
}

pub fn extrema(a: usize, b: usize, width: usize, biggest: bool) usize {
    // The bitwise ordering is monotone within a sign, reversed for negative numbers.
    const sign: usize = (@as(usize, 1) << @intCast((width - 1)));
    const infinity: usize = (if (width == 32) @as(usize, 0x7f800000) else 0x7ff0000000000000);
    if (((a & (sign - 1)) > infinity or (b & (sign - 1)) > infinity)) {
        return (if (width == 32) @as(usize, 0x7fc00000) else 0x7ff8000000000000);
    }
    const less: bool = (if (((a ^ b) & sign) != 0) a >= sign else (if (a >= sign) a > b else a < b));
    return (if (less != biggest) @as(usize, a) else b);
}

pub fn wasm_numeric(opcode: usize, lhs: usize, rhs: usize) Value {
    switch (opcode) {
        0x45 => return Value{ .ty = 1, .bits = @intFromBool(lhs == 0) }, // i32.eqz
        0x46 => return Value{ .ty = 1, .bits = @intFromBool(lhs == rhs) }, // i32.eq
        0x47 => return Value{ .ty = 1, .bits = @intFromBool(lhs != rhs) }, // i32.ne
        0x48 => return Value{ .ty = 1, .bits = @intFromBool((lhs ^ 0x80000000) < (rhs ^ 0x80000000)) }, // i32.lt_s
        0x49 => return Value{ .ty = 1, .bits = @intFromBool(lhs < rhs) }, // i32.lt_u
        0x4a => return Value{ .ty = 1, .bits = @intFromBool((lhs ^ 0x80000000) > (rhs ^ 0x80000000)) }, // i32.gt_s
        0x4b => return Value{ .ty = 1, .bits = @intFromBool(lhs > rhs) }, // i32.gt_u
        0x4c => return Value{ .ty = 1, .bits = @intFromBool((lhs ^ 0x80000000) <= (rhs ^ 0x80000000)) }, // i32.le_s
        0x4d => return Value{ .ty = 1, .bits = @intFromBool(lhs <= rhs) }, // i32.le_u
        0x4e => return Value{ .ty = 1, .bits = @intFromBool((lhs ^ 0x80000000) >= (rhs ^ 0x80000000)) }, // i32.ge_s
        0x4f => return Value{ .ty = 1, .bits = @intFromBool(lhs >= rhs) }, // i32.ge_u
        0x50 => return Value{ .ty = 1, .bits = @intFromBool(lhs == 0) }, // i64.eqz
        0x51 => return Value{ .ty = 1, .bits = @intFromBool(lhs == rhs) }, // i64.eq
        0x52 => return Value{ .ty = 1, .bits = @intFromBool(lhs != rhs) }, // i64.ne
        0x53 => return Value{ .ty = 1, .bits = @intFromBool((lhs ^ 0x8000000000000000) < (rhs ^ 0x8000000000000000)) }, // i64.lt_s
        0x54 => return Value{ .ty = 1, .bits = @intFromBool(lhs < rhs) }, // i64.lt_u
        0x55 => return Value{ .ty = 1, .bits = @intFromBool((lhs ^ 0x8000000000000000) > (rhs ^ 0x8000000000000000)) }, // i64.gt_s
        0x56 => return Value{ .ty = 1, .bits = @intFromBool(lhs > rhs) }, // i64.gt_u
        0x57 => return Value{ .ty = 1, .bits = @intFromBool((lhs ^ 0x8000000000000000) <= (rhs ^ 0x8000000000000000)) }, // i64.le_s
        0x58 => return Value{ .ty = 1, .bits = @intFromBool(lhs <= rhs) }, // i64.le_u
        0x59 => return Value{ .ty = 1, .bits = @intFromBool((lhs ^ 0x8000000000000000) >= (rhs ^ 0x8000000000000000)) }, // i64.ge_s
        0x5a => return Value{ .ty = 1, .bits = @intFromBool(lhs >= rhs) }, // i64.ge_u
        0x5b => return Value{ .ty = 1, .bits = @intFromBool(as_float32(lhs) == as_float32(rhs)) }, // f32.eq
        0x5c => return Value{ .ty = 1, .bits = @intFromBool(as_float32(lhs) != as_float32(rhs)) }, // f32.ne
        0x5d => return Value{ .ty = 1, .bits = @intFromBool(as_float32(lhs) < as_float32(rhs)) }, // f32.lt
        0x5e => return Value{ .ty = 1, .bits = @intFromBool(as_float32(lhs) > as_float32(rhs)) }, // f32.gt
        0x5f => return Value{ .ty = 1, .bits = @intFromBool(as_float32(lhs) <= as_float32(rhs)) }, // f32.le
        0x60 => return Value{ .ty = 1, .bits = @intFromBool(as_float32(lhs) >= as_float32(rhs)) }, // f32.ge
        0x61 => return Value{ .ty = 1, .bits = @intFromBool(as_float64(lhs) == as_float64(rhs)) }, // f64.eq
        0x62 => return Value{ .ty = 1, .bits = @intFromBool(as_float64(lhs) != as_float64(rhs)) }, // f64.ne
        0x63 => return Value{ .ty = 1, .bits = @intFromBool(as_float64(lhs) < as_float64(rhs)) }, // f64.lt
        0x64 => return Value{ .ty = 1, .bits = @intFromBool(as_float64(lhs) > as_float64(rhs)) }, // f64.gt
        0x65 => return Value{ .ty = 1, .bits = @intFromBool(as_float64(lhs) <= as_float64(rhs)) }, // f64.le
        0x66 => return Value{ .ty = 1, .bits = @intFromBool(as_float64(lhs) >= as_float64(rhs)) }, // f64.ge
        0x67 => return Value{ .ty = 1, .bits = count_bits(lhs, 32, 0) }, // i32.clz
        0x68 => return Value{ .ty = 1, .bits = count_bits(lhs, 32, 1) }, // i32.ctz
        0x69 => return Value{ .ty = 1, .bits = count_bits(lhs, 32, 2) }, // i32.popcnt
        0x6a => return Value{ .ty = 1, .bits = (lhs +% rhs) & 0xffffffff }, // i32.add
        0x6b => return Value{ .ty = 1, .bits = (lhs -% rhs) & 0xffffffff }, // i32.sub
        0x6c => return Value{ .ty = 1, .bits = (lhs *% rhs) & 0xffffffff }, // i32.mul
        0x6d => return divide_int(lhs, rhs, 32, true, false), // i32.div_s
        0x6e => return divide_int(lhs, rhs, 32, false, false), // i32.div_u
        0x6f => return divide_int(lhs, rhs, 32, true, true), // i32.rem_s
        0x70 => return divide_int(lhs, rhs, 32, false, true), // i32.rem_u
        0x71 => return Value{ .ty = 1, .bits = lhs & rhs }, // i32.and
        0x72 => return Value{ .ty = 1, .bits = lhs | rhs }, // i32.or
        0x73 => return Value{ .ty = 1, .bits = lhs ^ rhs }, // i32.xor
        0x74 => return Value{ .ty = 1, .bits = (lhs << @as(u6, @intCast((rhs & 31)))) & 0xffffffff }, // i32.shl
        0x75 => return Value{ .ty = 1, .bits = shift_signed(lhs, rhs, 32) }, // i32.shr_s
        0x76 => return Value{ .ty = 1, .bits = lhs >> @as(u6, @intCast((rhs & 31))) }, // i32.shr_u
        0x77 => return Value{ .ty = 1, .bits = rotate(lhs, rhs, 32) }, // i32.rotl
        0x78 => return Value{ .ty = 1, .bits = rotate(lhs, 32 - (rhs & 31), 32) }, // i32.rotr
        0x79 => return Value{ .ty = 1, .bits = count_bits(lhs, 64, 0) }, // i64.clz
        0x7a => return Value{ .ty = 1, .bits = count_bits(lhs, 64, 1) }, // i64.ctz
        0x7b => return Value{ .ty = 1, .bits = count_bits(lhs, 64, 2) }, // i64.popcnt
        0x7c => return Value{ .ty = 1, .bits = lhs +% rhs }, // i64.add
        0x7d => return Value{ .ty = 1, .bits = lhs -% rhs }, // i64.sub
        0x7e => return Value{ .ty = 1, .bits = lhs *% rhs }, // i64.mul
        0x7f => return divide_int(lhs, rhs, 64, true, false), // i64.div_s
        0x80 => return divide_int(lhs, rhs, 64, false, false), // i64.div_u
        0x81 => return divide_int(lhs, rhs, 64, true, true), // i64.rem_s
        0x82 => return divide_int(lhs, rhs, 64, false, true), // i64.rem_u
        0x83 => return Value{ .ty = 1, .bits = lhs & rhs }, // i64.and
        0x84 => return Value{ .ty = 1, .bits = lhs | rhs }, // i64.or
        0x85 => return Value{ .ty = 1, .bits = lhs ^ rhs }, // i64.xor
        0x86 => return Value{ .ty = 1, .bits = lhs << @as(u6, @intCast((rhs & 63))) }, // i64.shl
        0x87 => return Value{ .ty = 1, .bits = shift_signed(lhs, rhs, 64) }, // i64.shr_s
        0x88 => return Value{ .ty = 1, .bits = lhs >> @as(u6, @intCast((rhs & 63))) }, // i64.shr_u
        0x89 => return Value{ .ty = 1, .bits = rotate(lhs, rhs, 64) }, // i64.rotl
        0x8a => return Value{ .ty = 1, .bits = rotate(lhs, 64 - (rhs & 63), 64) }, // i64.rotr
        0x8b => return Value{ .ty = 1, .bits = lhs & 0x7fffffff }, // f32.abs
        0x8c => return Value{ .ty = 1, .bits = lhs ^ 0x80000000 }, // f32.neg
        0x8d => return Value{ .ty = 1, .bits = float_bits32(@ceil(as_float32(lhs))) }, // f32.ceil
        0x8e => return Value{ .ty = 1, .bits = float_bits32(@floor(as_float32(lhs))) }, // f32.floor
        0x8f => return Value{ .ty = 1, .bits = float_bits32(@trunc(as_float32(lhs))) }, // f32.trunc
        0x90 => return Value{ .ty = 1, .bits = nearest(lhs, 23, 8) }, // f32.nearest
        0x91 => return Value{ .ty = 1, .bits = float_bits32(@sqrt(as_float32(lhs))) }, // f32.sqrt
        0x92 => return Value{ .ty = 1, .bits = float_bits32(as_float32(lhs) + as_float32(rhs)) }, // f32.add
        0x93 => return Value{ .ty = 1, .bits = float_bits32(as_float32(lhs) - as_float32(rhs)) }, // f32.sub
        0x94 => return Value{ .ty = 1, .bits = float_bits32(as_float32(lhs) * as_float32(rhs)) }, // f32.mul
        0x95 => return Value{ .ty = 1, .bits = float_bits32(as_float32(lhs) / as_float32(rhs)) }, // f32.div
        0x96 => return Value{ .ty = 1, .bits = extrema(lhs, rhs, 32, false) }, // f32.min
        0x97 => return Value{ .ty = 1, .bits = extrema(lhs, rhs, 32, true) }, // f32.max
        0x98 => return Value{ .ty = 1, .bits = (lhs & 0x7fffffff) | (rhs & 0x80000000) }, // f32.copysign
        0x99 => return Value{ .ty = 1, .bits = lhs & 0x7fffffffffffffff }, // f64.abs
        0x9a => return Value{ .ty = 1, .bits = lhs ^ 0x8000000000000000 }, // f64.neg
        0x9b => return Value{ .ty = 1, .bits = float_bits64(@ceil(as_float64(lhs))) }, // f64.ceil
        0x9c => return Value{ .ty = 1, .bits = float_bits64(@floor(as_float64(lhs))) }, // f64.floor
        0x9d => return Value{ .ty = 1, .bits = float_bits64(@trunc(as_float64(lhs))) }, // f64.trunc
        0x9e => return Value{ .ty = 1, .bits = nearest(lhs, 52, 11) }, // f64.nearest
        0x9f => return Value{ .ty = 1, .bits = float_bits64(@sqrt(as_float64(lhs))) }, // f64.sqrt
        0xa0 => return Value{ .ty = 1, .bits = float_bits64(as_float64(lhs) + as_float64(rhs)) }, // f64.add
        0xa1 => return Value{ .ty = 1, .bits = float_bits64(as_float64(lhs) - as_float64(rhs)) }, // f64.sub
        0xa2 => return Value{ .ty = 1, .bits = float_bits64(as_float64(lhs) * as_float64(rhs)) }, // f64.mul
        0xa3 => return Value{ .ty = 1, .bits = float_bits64(as_float64(lhs) / as_float64(rhs)) }, // f64.div
        0xa4 => return Value{ .ty = 1, .bits = extrema(lhs, rhs, 64, false) }, // f64.min
        0xa5 => return Value{ .ty = 1, .bits = extrema(lhs, rhs, 64, true) }, // f64.max
        0xa6 => return Value{ .ty = 1, .bits = (lhs & 0x7fffffffffffffff) | (rhs & 0x8000000000000000) }, // f64.copysign
        0xa7 => return Value{ .ty = 1, .bits = lhs & 0xffffffff }, // i32.wrap_i64
        0xa8 => return to_integer(@as(f64, as_float32(lhs)), true, false), // i32.trunc_f32_s
        0xa9 => return to_integer(@as(f64, as_float32(lhs)), false, false), // i32.trunc_f32_u
        0xaa => return to_integer(as_float64(lhs), true, false), // i32.trunc_f64_s
        0xab => return to_integer(as_float64(lhs), false, false), // i32.trunc_f64_u
        0xac => return Value{ .ty = 1, .bits = if (lhs >= 0x80000000) lhs | 0xffffffff00000000 else lhs }, // i64.extend_i32_s
        0xad => return Value{ .ty = 1, .bits = lhs }, // i64.extend_i32_u
        0xae => return to_integer(@as(f64, as_float32(lhs)), true, true), // i64.trunc_f32_s
        0xaf => return to_integer(@as(f64, as_float32(lhs)), false, true), // i64.trunc_f32_u
        0xb0 => return to_integer(as_float64(lhs), true, true), // i64.trunc_f64_s
        0xb1 => return to_integer(as_float64(lhs), false, true), // i64.trunc_f64_u
        0xb2 => return Value{ .ty = 1, .bits = float_bits32(@as(f32, @floatFromInt(@as(i32, @bitCast(@as(u32, @truncate(lhs))))))) }, // f32.convert_i32_s
        0xb3 => return Value{ .ty = 1, .bits = float_bits32(@as(f32, @floatFromInt(@as(u32, @truncate(lhs))))) }, // f32.convert_i32_u
        0xb4 => return Value{ .ty = 1, .bits = float_bits32(@as(f32, @floatFromInt(@as(i64, @bitCast(@as(u64, lhs)))))) }, // f32.convert_i64_s
        0xb5 => return Value{ .ty = 1, .bits = float_bits32(@as(f32, @floatFromInt(@as(u64, lhs)))) }, // f32.convert_i64_u
        0xb6 => return Value{ .ty = 1, .bits = float_bits32(@as(f32, @floatCast(as_float64(lhs)))) }, // f32.demote_f64
        0xb7 => return Value{ .ty = 1, .bits = float_bits64(@as(f64, @floatFromInt(@as(i32, @bitCast(@as(u32, @truncate(lhs))))))) }, // f64.convert_i32_s
        0xb8 => return Value{ .ty = 1, .bits = float_bits64(@as(f64, @floatFromInt(@as(u32, @truncate(lhs))))) }, // f64.convert_i32_u
        0xb9 => return Value{ .ty = 1, .bits = float_bits64(@as(f64, @floatFromInt(@as(i64, @bitCast(@as(u64, lhs)))))) }, // f64.convert_i64_s
        0xba => return Value{ .ty = 1, .bits = float_bits64(@as(f64, @floatFromInt(@as(u64, lhs)))) }, // f64.convert_i64_u
        0xbb => return Value{ .ty = 1, .bits = float_bits64(@as(f64, as_float32(lhs))) }, // f64.promote_f32
        0xbc => return Value{ .ty = 1, .bits = lhs }, // i32.reinterpret_f32
        0xbd => return Value{ .ty = 1, .bits = lhs }, // i64.reinterpret_f64
        0xbe => return Value{ .ty = 1, .bits = lhs }, // f32.reinterpret_i32
        0xbf => return Value{ .ty = 1, .bits = lhs }, // f64.reinterpret_i64
        else => return Value{ .ty = 0, .bits = 0 },
    }
}
