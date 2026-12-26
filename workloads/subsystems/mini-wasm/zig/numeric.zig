const std = @import("std");
const Value = @import("model.zig").Value;

fn as_float32(x: u64) f32 {
    return @bitCast(@as(u32, @truncate(x)));
}
fn float_bits32(x: f32) u64 {
    if (std.math.isNan(x)) return 0x7fc00000;
    return @as(u32, @bitCast(x));
}

fn as_float64(x: u64) f64 {
    return @bitCast(x);
}
fn float_bits64(x: f64) u64 {
    if (std.math.isNan(x)) return 0x7ff8000000000000;
    return @bitCast(x);
}

fn to_integer(value: f64, signed_value: bool, wide: bool) Value {
    const x = @trunc(value);
    const bound: f64 = if (wide) 9223372036854775808.0 else 2147483648.0;
    const low = if (signed_value) -bound else 0.0;
    const high = if (signed_value) bound else 2.0 * bound;
    if (!(x >= low and x < high)) return .{ .ty = 0, .bits = 0 };
    const bits: u64 = if (signed_value) @bitCast(@as(i64, @intFromFloat(x))) else @intFromFloat(x);
    return .{ .ty = 1, .bits = if (wide) bits else bits & 0xffffffff };
}

fn nearest(bits: u64, fraction: u6, exponent: u6) u64 {
    // Round the significand to nearest, ties to even; retain the sign of a zero result.
    const bias: u64 = (@as(u64, 1) << (exponent - 1)) - 1;
    const sign: u64 = @as(u64, 1) << (fraction + exponent);
    const magnitude: u64 = bits & (sign - 1);
    const exp: u64 = magnitude >> fraction;
    if (exp > (2 * bias)) {
        if ((magnitude & ((@as(u64, 1) << fraction) - 1)) != 0) {
            return if (fraction == 23) 0x7fc00000 else 0x7ff8000000000000;
        }
        return bits;
    }
    if (exp >= (bias + fraction)) {
        return bits;
    }
    if (exp < bias) {
        if (magnitude <= ((bias - 1) << fraction)) {
            return bits & sign;
        }
        return (bits & sign) | (bias << fraction);
    }
    const unit: u64 = @as(u64, 1) << @as(u6, @intCast((bias + fraction) - exp));
    const tail: u64 = bits & (unit - 1);
    var integral: u64 = bits - tail;
    if (tail > (unit / 2) or (tail == (unit / 2) and (integral & unit) != 0)) {
        integral += unit;
    }
    return integral;
}

fn extrema(a: u64, b: u64, width: u7, biggest: bool) u64 {
    // The bitwise ordering is monotone within a sign, reversed for negative numbers.
    const sign: u64 = @as(u64, 1) << @as(u6, @intCast(width - 1));
    const infinity: u64 = if (width == 32) 0x7f800000 else 0x7ff0000000000000;
    if ((a & (sign - 1)) > infinity or (b & (sign - 1)) > infinity) {
        return if (width == 32) 0x7fc00000 else 0x7ff8000000000000;
    }
    const less: bool = if (((a ^ b) & sign) != 0) a >= sign else (if (a >= sign) a > b else a < b);
    return if (less != biggest) a else b;
}

pub fn wasm_numeric(opcode: u8, lhs: u64, rhs: u64) Value {
    switch (opcode) {
        0x45 => return .{ .ty = 1, .bits = @intFromBool(@as(u32, @truncate(lhs)) == 0) },
        0x46 => return .{ .ty = 1, .bits = @intFromBool(@as(u32, @truncate(lhs)) == @as(u32, @truncate(rhs))) },
        0x47 => return .{ .ty = 1, .bits = @intFromBool(@as(u32, @truncate(lhs)) != @as(u32, @truncate(rhs))) },
        0x48 => return .{ .ty = 1, .bits = @intFromBool(@as(i32, @bitCast(@as(u32, @truncate(lhs)))) < @as(i32, @bitCast(@as(u32, @truncate(rhs))))) },
        0x49 => return .{ .ty = 1, .bits = @intFromBool(@as(u32, @truncate(lhs)) < @as(u32, @truncate(rhs))) },
        0x4a => return .{ .ty = 1, .bits = @intFromBool(@as(i32, @bitCast(@as(u32, @truncate(lhs)))) > @as(i32, @bitCast(@as(u32, @truncate(rhs))))) },
        0x4b => return .{ .ty = 1, .bits = @intFromBool(@as(u32, @truncate(lhs)) > @as(u32, @truncate(rhs))) },
        0x4c => return .{ .ty = 1, .bits = @intFromBool(@as(i32, @bitCast(@as(u32, @truncate(lhs)))) <= @as(i32, @bitCast(@as(u32, @truncate(rhs))))) },
        0x4d => return .{ .ty = 1, .bits = @intFromBool(@as(u32, @truncate(lhs)) <= @as(u32, @truncate(rhs))) },
        0x4e => return .{ .ty = 1, .bits = @intFromBool(@as(i32, @bitCast(@as(u32, @truncate(lhs)))) >= @as(i32, @bitCast(@as(u32, @truncate(rhs))))) },
        0x4f => return .{ .ty = 1, .bits = @intFromBool(@as(u32, @truncate(lhs)) >= @as(u32, @truncate(rhs))) },
        0x50 => return .{ .ty = 1, .bits = @intFromBool(lhs == 0) },
        0x51 => return .{ .ty = 1, .bits = @intFromBool(lhs == rhs) },
        0x52 => return .{ .ty = 1, .bits = @intFromBool(lhs != rhs) },
        0x53 => return .{ .ty = 1, .bits = @intFromBool(@as(i64, @bitCast(lhs)) < @as(i64, @bitCast(rhs))) },
        0x54 => return .{ .ty = 1, .bits = @intFromBool(lhs < rhs) },
        0x55 => return .{ .ty = 1, .bits = @intFromBool(@as(i64, @bitCast(lhs)) > @as(i64, @bitCast(rhs))) },
        0x56 => return .{ .ty = 1, .bits = @intFromBool(lhs > rhs) },
        0x57 => return .{ .ty = 1, .bits = @intFromBool(@as(i64, @bitCast(lhs)) <= @as(i64, @bitCast(rhs))) },
        0x58 => return .{ .ty = 1, .bits = @intFromBool(lhs <= rhs) },
        0x59 => return .{ .ty = 1, .bits = @intFromBool(@as(i64, @bitCast(lhs)) >= @as(i64, @bitCast(rhs))) },
        0x5a => return .{ .ty = 1, .bits = @intFromBool(lhs >= rhs) },
        0x5b => return .{ .ty = 1, .bits = @intFromBool(as_float32(lhs) == as_float32(rhs)) },
        0x5c => return .{ .ty = 1, .bits = @intFromBool(as_float32(lhs) != as_float32(rhs)) },
        0x5d => return .{ .ty = 1, .bits = @intFromBool(as_float32(lhs) < as_float32(rhs)) },
        0x5e => return .{ .ty = 1, .bits = @intFromBool(as_float32(lhs) > as_float32(rhs)) },
        0x5f => return .{ .ty = 1, .bits = @intFromBool(as_float32(lhs) <= as_float32(rhs)) },
        0x60 => return .{ .ty = 1, .bits = @intFromBool(as_float32(lhs) >= as_float32(rhs)) },
        0x61 => return .{ .ty = 1, .bits = @intFromBool(as_float64(lhs) == as_float64(rhs)) },
        0x62 => return .{ .ty = 1, .bits = @intFromBool(as_float64(lhs) != as_float64(rhs)) },
        0x63 => return .{ .ty = 1, .bits = @intFromBool(as_float64(lhs) < as_float64(rhs)) },
        0x64 => return .{ .ty = 1, .bits = @intFromBool(as_float64(lhs) > as_float64(rhs)) },
        0x65 => return .{ .ty = 1, .bits = @intFromBool(as_float64(lhs) <= as_float64(rhs)) },
        0x66 => return .{ .ty = 1, .bits = @intFromBool(as_float64(lhs) >= as_float64(rhs)) },
        0x67 => return .{ .ty = 1, .bits = @clz(@as(u32, @truncate(lhs))) },
        0x68 => return .{ .ty = 1, .bits = @ctz(@as(u32, @truncate(lhs))) },
        0x69 => return .{ .ty = 1, .bits = @popCount(@as(u32, @truncate(lhs))) },
        0x6a => return .{ .ty = 1, .bits = @as(u32, @truncate(lhs)) +% @as(u32, @truncate(rhs)) },
        0x6b => return .{ .ty = 1, .bits = @as(u32, @truncate(lhs)) -% @as(u32, @truncate(rhs)) },
        0x6c => return .{ .ty = 1, .bits = @as(u32, @truncate(lhs)) *% @as(u32, @truncate(rhs)) },
        0x6d => {
            const a: i32 = @bitCast(@as(u32, @truncate(lhs)));
            const b: i32 = @bitCast(@as(u32, @truncate(rhs)));
            if (b == 0 or (a == std.math.minInt(i32) and b == -1)) return .{ .ty = 0, .bits = 0 };
            return .{ .ty = 1, .bits = @as(u32, @bitCast(@divTrunc(a, b))) };
        },
        0x6e => {
            const a: u32 = @truncate(lhs);
            const b: u32 = @truncate(rhs);
            if (b == 0) return .{ .ty = 0, .bits = 0 };
            return .{ .ty = 1, .bits = a / b };
        },
        0x6f => {
            const a: i32 = @bitCast(@as(u32, @truncate(lhs)));
            const b: i32 = @bitCast(@as(u32, @truncate(rhs)));
            if (b == 0) return .{ .ty = 0, .bits = 0 };
            if (b == -1) return .{ .ty = 1, .bits = 0 };
            return .{ .ty = 1, .bits = @as(u32, @bitCast(a -% @divTrunc(a, b) *% b)) };
        },
        0x70 => {
            const a: u32 = @truncate(lhs);
            const b: u32 = @truncate(rhs);
            if (b == 0) return .{ .ty = 0, .bits = 0 };
            return .{ .ty = 1, .bits = a % b };
        },
        0x71 => return .{ .ty = 1, .bits = lhs & rhs },
        0x72 => return .{ .ty = 1, .bits = lhs | rhs },
        0x73 => return .{ .ty = 1, .bits = lhs ^ rhs },
        0x74 => return .{ .ty = 1, .bits = @as(u32, @truncate(lhs)) << @as(u5, @truncate(rhs)) },
        0x75 => return .{ .ty = 1, .bits = @as(u32, @bitCast(@as(i32, @bitCast(@as(u32, @truncate(lhs)))) >> @as(u5, @truncate(rhs)))) },
        0x76 => return .{ .ty = 1, .bits = @as(u32, @truncate(lhs)) >> @as(u5, @truncate(rhs)) },
        0x77 => return .{ .ty = 1, .bits = std.math.rotl(u32, @as(u32, @truncate(lhs)), @as(u5, @truncate(rhs))) },
        0x78 => return .{ .ty = 1, .bits = std.math.rotr(u32, @as(u32, @truncate(lhs)), @as(u5, @truncate(rhs))) },
        0x79 => return .{ .ty = 1, .bits = @clz(lhs) },
        0x7a => return .{ .ty = 1, .bits = @ctz(lhs) },
        0x7b => return .{ .ty = 1, .bits = @popCount(lhs) },
        0x7c => return .{ .ty = 1, .bits = lhs +% rhs },
        0x7d => return .{ .ty = 1, .bits = lhs -% rhs },
        0x7e => return .{ .ty = 1, .bits = lhs *% rhs },
        0x7f => {
            const a: i64 = @bitCast(lhs);
            const b: i64 = @bitCast(rhs);
            if (b == 0 or (a == std.math.minInt(i64) and b == -1)) return .{ .ty = 0, .bits = 0 };
            return .{ .ty = 1, .bits = @bitCast(@divTrunc(a, b)) };
        },
        0x80 => {
            if (rhs == 0) return .{ .ty = 0, .bits = 0 };
            return .{ .ty = 1, .bits = lhs / rhs };
        },
        0x81 => {
            const a: i64 = @bitCast(lhs);
            const b: i64 = @bitCast(rhs);
            if (b == 0) return .{ .ty = 0, .bits = 0 };
            if (b == -1) return .{ .ty = 1, .bits = 0 };
            return .{ .ty = 1, .bits = @bitCast(a -% @divTrunc(a, b) *% b) };
        },
        0x82 => {
            if (rhs == 0) return .{ .ty = 0, .bits = 0 };
            return .{ .ty = 1, .bits = lhs % rhs };
        },
        0x83 => return .{ .ty = 1, .bits = lhs & rhs },
        0x84 => return .{ .ty = 1, .bits = lhs | rhs },
        0x85 => return .{ .ty = 1, .bits = lhs ^ rhs },
        0x86 => return .{ .ty = 1, .bits = lhs << @as(u6, @truncate(rhs)) },
        0x87 => return .{ .ty = 1, .bits = @bitCast(@as(i64, @bitCast(lhs)) >> @as(u6, @truncate(rhs))) },
        0x88 => return .{ .ty = 1, .bits = lhs >> @as(u6, @truncate(rhs)) },
        0x89 => return .{ .ty = 1, .bits = std.math.rotl(u64, lhs, @as(u6, @truncate(rhs))) },
        0x8a => return .{ .ty = 1, .bits = std.math.rotr(u64, lhs, @as(u6, @truncate(rhs))) },
        0x8b => return .{ .ty = 1, .bits = lhs & 0x7fffffff },
        0x8c => return .{ .ty = 1, .bits = lhs ^ 0x80000000 },
        0x8d => return .{ .ty = 1, .bits = float_bits32(@ceil(as_float32(lhs))) },
        0x8e => return .{ .ty = 1, .bits = float_bits32(@floor(as_float32(lhs))) },
        0x8f => return .{ .ty = 1, .bits = float_bits32(@trunc(as_float32(lhs))) },
        0x90 => return .{ .ty = 1, .bits = nearest(lhs, 23, 8) },
        0x91 => return .{ .ty = 1, .bits = float_bits32(@sqrt(as_float32(lhs))) },
        0x92 => return .{ .ty = 1, .bits = float_bits32(as_float32(lhs) + as_float32(rhs)) },
        0x93 => return .{ .ty = 1, .bits = float_bits32(as_float32(lhs) - as_float32(rhs)) },
        0x94 => return .{ .ty = 1, .bits = float_bits32(as_float32(lhs) * as_float32(rhs)) },
        0x95 => return .{ .ty = 1, .bits = float_bits32(as_float32(lhs) / as_float32(rhs)) },
        0x96 => return .{ .ty = 1, .bits = extrema(lhs, rhs, 32, false) },
        0x97 => return .{ .ty = 1, .bits = extrema(lhs, rhs, 32, true) },
        0x98 => return .{ .ty = 1, .bits = (lhs & 0x7fffffff) | (rhs & 0x80000000) },
        0x99 => return .{ .ty = 1, .bits = lhs & 0x7fffffffffffffff },
        0x9a => return .{ .ty = 1, .bits = lhs ^ 0x8000000000000000 },
        0x9b => return .{ .ty = 1, .bits = float_bits64(@ceil(as_float64(lhs))) },
        0x9c => return .{ .ty = 1, .bits = float_bits64(@floor(as_float64(lhs))) },
        0x9d => return .{ .ty = 1, .bits = float_bits64(@trunc(as_float64(lhs))) },
        0x9e => return .{ .ty = 1, .bits = nearest(lhs, 52, 11) },
        0x9f => return .{ .ty = 1, .bits = float_bits64(@sqrt(as_float64(lhs))) },
        0xa0 => return .{ .ty = 1, .bits = float_bits64(as_float64(lhs) + as_float64(rhs)) },
        0xa1 => return .{ .ty = 1, .bits = float_bits64(as_float64(lhs) - as_float64(rhs)) },
        0xa2 => return .{ .ty = 1, .bits = float_bits64(as_float64(lhs) * as_float64(rhs)) },
        0xa3 => return .{ .ty = 1, .bits = float_bits64(as_float64(lhs) / as_float64(rhs)) },
        0xa4 => return .{ .ty = 1, .bits = extrema(lhs, rhs, 64, false) },
        0xa5 => return .{ .ty = 1, .bits = extrema(lhs, rhs, 64, true) },
        0xa6 => return .{ .ty = 1, .bits = (lhs & 0x7fffffffffffffff) | (rhs & 0x8000000000000000) },
        0xa7 => return .{ .ty = 1, .bits = @as(u32, @truncate(lhs)) },
        0xa8 => return to_integer(@as(f64, as_float32(lhs)), true, false),
        0xa9 => return to_integer(@as(f64, as_float32(lhs)), false, false),
        0xaa => return to_integer(as_float64(lhs), true, false),
        0xab => return to_integer(as_float64(lhs), false, false),
        0xac => return .{ .ty = 1, .bits = @bitCast(@as(i64, @as(i32, @bitCast(@as(u32, @truncate(lhs)))))) },
        0xad => return .{ .ty = 1, .bits = lhs },
        0xae => return to_integer(@as(f64, as_float32(lhs)), true, true),
        0xaf => return to_integer(@as(f64, as_float32(lhs)), false, true),
        0xb0 => return to_integer(as_float64(lhs), true, true),
        0xb1 => return to_integer(as_float64(lhs), false, true),
        0xb2 => return .{ .ty = 1, .bits = float_bits32(@as(f32, @floatFromInt(@as(i32, @bitCast(@as(u32, @truncate(lhs))))))) },
        0xb3 => return .{ .ty = 1, .bits = float_bits32(@as(f32, @floatFromInt(@as(u32, @truncate(lhs))))) },
        0xb4 => return .{ .ty = 1, .bits = float_bits32(@as(f32, @floatFromInt(@as(i64, @bitCast(lhs))))) },
        0xb5 => return .{ .ty = 1, .bits = float_bits32(@as(f32, @floatFromInt(lhs))) },
        0xb6 => return .{ .ty = 1, .bits = float_bits32(@as(f32, @floatCast(as_float64(lhs)))) },
        0xb7 => return .{ .ty = 1, .bits = float_bits64(@as(f64, @floatFromInt(@as(i32, @bitCast(@as(u32, @truncate(lhs))))))) },
        0xb8 => return .{ .ty = 1, .bits = float_bits64(@as(f64, @floatFromInt(@as(u32, @truncate(lhs))))) },
        0xb9 => return .{ .ty = 1, .bits = float_bits64(@as(f64, @floatFromInt(@as(i64, @bitCast(lhs))))) },
        0xba => return .{ .ty = 1, .bits = float_bits64(@as(f64, @floatFromInt(lhs))) },
        0xbb => return .{ .ty = 1, .bits = float_bits64(@as(f64, as_float32(lhs))) },
        0xbc...0xbf => return .{ .ty = 1, .bits = lhs },
        else => return .{ .ty = 0, .bits = 0 },
    }
}
