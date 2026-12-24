use super::*;

fn as_float32(x: usize) -> f32 {
    f32::from_bits(x as u32)
}
fn float_bits32(x: f32) -> usize {
    if x.is_nan() {
        return 0x7fc00000;
    }
    x.to_bits() as usize
}

fn as_float64(x: usize) -> f64 {
    f64::from_bits(x as u64)
}
fn float_bits64(x: f64) -> usize {
    if x.is_nan() {
        return 0x7ff8000000000000usize;
    }
    x.to_bits() as usize
}

fn to_integer(value: f64, signed_value: bool, wide: bool) -> Value {
    let x = value.trunc();
    let bound = if wide {
        9223372036854775808.0
    } else {
        2147483648.0
    };
    let low = if signed_value { -bound } else { 0.0 };
    let high = if signed_value { bound } else { 2.0 * bound };
    if !(x >= low && x < high) {
        return Value { ty: 0, bits: 0 };
    }
    let bits = if signed_value {
        x as i64 as usize
    } else {
        x as usize
    };
    Value {
        ty: 1,
        bits: if wide { bits } else { bits & 0xffffffff },
    }
}

pub(super) fn divide_int(lhs: usize, rhs: usize, width: usize, sign: bool, rem: bool) -> Value {
    if rhs == 0 {
        return Value { ty: 0, bits: 0 };
    }
    let top: usize = 1usize << (width - 1);
    let mask: usize = top | (top - 1);
    if sign && !rem && lhs == top && rhs == mask {
        return Value { ty: 0, bits: 0 };
    }
    let neg_a: bool = sign && lhs >= top;
    let neg_b: bool = sign && rhs >= top;
    let a: usize = if neg_a { (mask - lhs) + 1 } else { lhs };
    let b: usize = if neg_b { (mask - rhs) + 1 } else { rhs };
    let mut value: usize = if rem { a % b } else { a / b };
    if value != 0 && (if rem { neg_a } else { neg_a != neg_b }) {
        value = (mask - value) + 1;
    }
    return Value { ty: 1, bits: value };
}

pub(super) fn shift_signed(lhs: usize, rhs: usize, width: usize) -> usize {
    let shift: usize = rhs & (width - 1);
    let top: usize = 1usize << (width - 1);
    let mask: usize = top | (top - 1);
    if lhs >= top {
        return mask ^ ((lhs ^ mask) >> shift);
    }
    return lhs >> shift;
}

pub(super) fn rotate(lhs: usize, rhs: usize, width: usize) -> usize {
    let shift: usize = rhs & (width - 1);
    if shift == 0 {
        return lhs;
    }
    let mask: usize = if width == 32 {
        0xffffffffusize
    } else {
        0xffffffffffffffffusize
    };
    return ((lhs << shift) | (lhs >> (width - shift))) & mask;
}

pub(super) fn count_bits(value: usize, width: usize, operation: usize) -> usize {
    let mut n: usize = 0;
    for i in 0usize..width {
        let shift: usize = if operation == 0 { (width - i) - 1 } else { i };
        let bit: usize = (value >> shift) & 1;
        if operation == 2 {
            n += bit;
        } else if bit != 0 {
            return i;
        } else {
            n += 1;
        }
    }
    return n;
}

pub(super) fn nearest(bits: usize, fraction: usize, exponent: usize) -> usize {
    // Round the significand to nearest, ties to even; retain the sign of a zero result.
    let bias: usize = (1usize << (exponent - 1)) - 1;
    let sign: usize = 1usize << (fraction + exponent);
    let magnitude: usize = bits & (sign - 1);
    let exp: usize = magnitude >> fraction;
    if exp > (2 * bias) {
        if (magnitude & ((1usize << fraction) - 1)) != 0 {
            return if fraction == 23 {
                0x7fc00000
            } else {
                0x7ff8000000000000usize
            };
        }
        return bits;
    }
    if exp >= (bias + fraction) {
        return bits;
    }
    if exp < bias {
        if magnitude <= ((bias - 1) << fraction) {
            return bits & sign;
        }
        return (bits & sign) | (bias << fraction);
    }
    let unit: usize = 1usize << ((bias + fraction) - exp);
    let tail: usize = bits & (unit - 1);
    let mut integral: usize = bits - tail;
    if tail > (unit / 2) || (tail == (unit / 2) && (integral & unit) != 0) {
        integral += unit;
    }
    return integral;
}

pub(super) fn extrema(a: usize, b: usize, width: usize, biggest: bool) -> usize {
    // The bitwise ordering is monotone within a sign, reversed for negative numbers.
    let sign: usize = 1usize << (width - 1);
    let infinity: usize = if width == 32 {
        0x7f800000
    } else {
        0x7ff0000000000000usize
    };
    if (a & (sign - 1)) > infinity || (b & (sign - 1)) > infinity {
        return if width == 32 {
            0x7fc00000
        } else {
            0x7ff8000000000000usize
        };
    }
    let less: bool = if ((a ^ b) & sign) != 0 {
        a >= sign
    } else {
        if a >= sign {
            a > b
        } else {
            a < b
        }
    };
    return if less != biggest { a } else { b };
}

pub(super) fn wasm_numeric(opcode: usize, lhs: usize, rhs: usize) -> Value {
    match opcode {
        0x45 => Value {
            ty: 1,
            bits: (lhs == 0) as usize,
        }, // i32.eqz
        0x46 => Value {
            ty: 1,
            bits: (lhs == rhs) as usize,
        }, // i32.eq
        0x47 => Value {
            ty: 1,
            bits: (lhs != rhs) as usize,
        }, // i32.ne
        0x48 => Value {
            ty: 1,
            bits: ((lhs ^ 0x80000000usize) < (rhs ^ 0x80000000usize)) as usize,
        }, // i32.lt_s
        0x49 => Value {
            ty: 1,
            bits: (lhs < rhs) as usize,
        }, // i32.lt_u
        0x4a => Value {
            ty: 1,
            bits: ((lhs ^ 0x80000000usize) > (rhs ^ 0x80000000usize)) as usize,
        }, // i32.gt_s
        0x4b => Value {
            ty: 1,
            bits: (lhs > rhs) as usize,
        }, // i32.gt_u
        0x4c => Value {
            ty: 1,
            bits: ((lhs ^ 0x80000000usize) <= (rhs ^ 0x80000000usize)) as usize,
        }, // i32.le_s
        0x4d => Value {
            ty: 1,
            bits: (lhs <= rhs) as usize,
        }, // i32.le_u
        0x4e => Value {
            ty: 1,
            bits: ((lhs ^ 0x80000000usize) >= (rhs ^ 0x80000000usize)) as usize,
        }, // i32.ge_s
        0x4f => Value {
            ty: 1,
            bits: (lhs >= rhs) as usize,
        }, // i32.ge_u
        0x50 => Value {
            ty: 1,
            bits: (lhs == 0) as usize,
        }, // i64.eqz
        0x51 => Value {
            ty: 1,
            bits: (lhs == rhs) as usize,
        }, // i64.eq
        0x52 => Value {
            ty: 1,
            bits: (lhs != rhs) as usize,
        }, // i64.ne
        0x53 => Value {
            ty: 1,
            bits: ((lhs ^ 0x8000000000000000usize) < (rhs ^ 0x8000000000000000usize)) as usize,
        }, // i64.lt_s
        0x54 => Value {
            ty: 1,
            bits: (lhs < rhs) as usize,
        }, // i64.lt_u
        0x55 => Value {
            ty: 1,
            bits: ((lhs ^ 0x8000000000000000usize) > (rhs ^ 0x8000000000000000usize)) as usize,
        }, // i64.gt_s
        0x56 => Value {
            ty: 1,
            bits: (lhs > rhs) as usize,
        }, // i64.gt_u
        0x57 => Value {
            ty: 1,
            bits: ((lhs ^ 0x8000000000000000usize) <= (rhs ^ 0x8000000000000000usize)) as usize,
        }, // i64.le_s
        0x58 => Value {
            ty: 1,
            bits: (lhs <= rhs) as usize,
        }, // i64.le_u
        0x59 => Value {
            ty: 1,
            bits: ((lhs ^ 0x8000000000000000usize) >= (rhs ^ 0x8000000000000000usize)) as usize,
        }, // i64.ge_s
        0x5a => Value {
            ty: 1,
            bits: (lhs >= rhs) as usize,
        }, // i64.ge_u
        0x5b => Value {
            ty: 1,
            bits: (as_float32(lhs) == as_float32(rhs)) as usize,
        }, // f32.eq
        0x5c => Value {
            ty: 1,
            bits: (as_float32(lhs) != as_float32(rhs)) as usize,
        }, // f32.ne
        0x5d => Value {
            ty: 1,
            bits: (as_float32(lhs) < as_float32(rhs)) as usize,
        }, // f32.lt
        0x5e => Value {
            ty: 1,
            bits: (as_float32(lhs) > as_float32(rhs)) as usize,
        }, // f32.gt
        0x5f => Value {
            ty: 1,
            bits: (as_float32(lhs) <= as_float32(rhs)) as usize,
        }, // f32.le
        0x60 => Value {
            ty: 1,
            bits: (as_float32(lhs) >= as_float32(rhs)) as usize,
        }, // f32.ge
        0x61 => Value {
            ty: 1,
            bits: (as_float64(lhs) == as_float64(rhs)) as usize,
        }, // f64.eq
        0x62 => Value {
            ty: 1,
            bits: (as_float64(lhs) != as_float64(rhs)) as usize,
        }, // f64.ne
        0x63 => Value {
            ty: 1,
            bits: (as_float64(lhs) < as_float64(rhs)) as usize,
        }, // f64.lt
        0x64 => Value {
            ty: 1,
            bits: (as_float64(lhs) > as_float64(rhs)) as usize,
        }, // f64.gt
        0x65 => Value {
            ty: 1,
            bits: (as_float64(lhs) <= as_float64(rhs)) as usize,
        }, // f64.le
        0x66 => Value {
            ty: 1,
            bits: (as_float64(lhs) >= as_float64(rhs)) as usize,
        }, // f64.ge
        0x67 => Value {
            ty: 1,
            bits: count_bits(lhs, 32, 0),
        }, // i32.clz
        0x68 => Value {
            ty: 1,
            bits: count_bits(lhs, 32, 1),
        }, // i32.ctz
        0x69 => Value {
            ty: 1,
            bits: count_bits(lhs, 32, 2),
        }, // i32.popcnt
        0x6a => Value {
            ty: 1,
            bits: (lhs.wrapping_add(rhs)) & 0xffffffffusize,
        }, // i32.add
        0x6b => Value {
            ty: 1,
            bits: (lhs.wrapping_sub(rhs)) & 0xffffffffusize,
        }, // i32.sub
        0x6c => Value {
            ty: 1,
            bits: (lhs.wrapping_mul(rhs)) & 0xffffffffusize,
        }, // i32.mul
        0x6d => divide_int(lhs, rhs, 32, true, false), // i32.div_s
        0x6e => divide_int(lhs, rhs, 32, false, false), // i32.div_u
        0x6f => divide_int(lhs, rhs, 32, true, true),  // i32.rem_s
        0x70 => divide_int(lhs, rhs, 32, false, true), // i32.rem_u
        0x71 => Value {
            ty: 1,
            bits: lhs & rhs,
        }, // i32.and
        0x72 => Value {
            ty: 1,
            bits: lhs | rhs,
        }, // i32.or
        0x73 => Value {
            ty: 1,
            bits: lhs ^ rhs,
        }, // i32.xor
        0x74 => Value {
            ty: 1,
            bits: (lhs << (rhs & 31)) & 0xffffffffusize,
        }, // i32.shl
        0x75 => Value {
            ty: 1,
            bits: shift_signed(lhs, rhs, 32),
        }, // i32.shr_s
        0x76 => Value {
            ty: 1,
            bits: lhs >> (rhs & 31),
        }, // i32.shr_u
        0x77 => Value {
            ty: 1,
            bits: rotate(lhs, rhs, 32),
        }, // i32.rotl
        0x78 => Value {
            ty: 1,
            bits: rotate(lhs, 32 - (rhs & 31), 32),
        }, // i32.rotr
        0x79 => Value {
            ty: 1,
            bits: count_bits(lhs, 64, 0),
        }, // i64.clz
        0x7a => Value {
            ty: 1,
            bits: count_bits(lhs, 64, 1),
        }, // i64.ctz
        0x7b => Value {
            ty: 1,
            bits: count_bits(lhs, 64, 2),
        }, // i64.popcnt
        0x7c => Value {
            ty: 1,
            bits: lhs.wrapping_add(rhs),
        }, // i64.add
        0x7d => Value {
            ty: 1,
            bits: lhs.wrapping_sub(rhs),
        }, // i64.sub
        0x7e => Value {
            ty: 1,
            bits: lhs.wrapping_mul(rhs),
        }, // i64.mul
        0x7f => divide_int(lhs, rhs, 64, true, false), // i64.div_s
        0x80 => divide_int(lhs, rhs, 64, false, false), // i64.div_u
        0x81 => divide_int(lhs, rhs, 64, true, true),  // i64.rem_s
        0x82 => divide_int(lhs, rhs, 64, false, true), // i64.rem_u
        0x83 => Value {
            ty: 1,
            bits: lhs & rhs,
        }, // i64.and
        0x84 => Value {
            ty: 1,
            bits: lhs | rhs,
        }, // i64.or
        0x85 => Value {
            ty: 1,
            bits: lhs ^ rhs,
        }, // i64.xor
        0x86 => Value {
            ty: 1,
            bits: lhs << (rhs & 63),
        }, // i64.shl
        0x87 => Value {
            ty: 1,
            bits: shift_signed(lhs, rhs, 64),
        }, // i64.shr_s
        0x88 => Value {
            ty: 1,
            bits: lhs >> (rhs & 63),
        }, // i64.shr_u
        0x89 => Value {
            ty: 1,
            bits: rotate(lhs, rhs, 64),
        }, // i64.rotl
        0x8a => Value {
            ty: 1,
            bits: rotate(lhs, 64 - (rhs & 63), 64),
        }, // i64.rotr
        0x8b => Value {
            ty: 1,
            bits: lhs & 0x7fffffff,
        }, // f32.abs
        0x8c => Value {
            ty: 1,
            bits: lhs ^ 0x80000000usize,
        }, // f32.neg
        0x8d => Value {
            ty: 1,
            bits: float_bits32(as_float32(lhs).ceil()),
        }, // f32.ceil
        0x8e => Value {
            ty: 1,
            bits: float_bits32(as_float32(lhs).floor()),
        }, // f32.floor
        0x8f => Value {
            ty: 1,
            bits: float_bits32(as_float32(lhs).trunc()),
        }, // f32.trunc
        0x90 => Value {
            ty: 1,
            bits: nearest(lhs, 23, 8),
        }, // f32.nearest
        0x91 => Value {
            ty: 1,
            bits: float_bits32(as_float32(lhs).sqrt()),
        }, // f32.sqrt
        0x92 => Value {
            ty: 1,
            bits: float_bits32(as_float32(lhs) + as_float32(rhs)),
        }, // f32.add
        0x93 => Value {
            ty: 1,
            bits: float_bits32(as_float32(lhs) - as_float32(rhs)),
        }, // f32.sub
        0x94 => Value {
            ty: 1,
            bits: float_bits32(as_float32(lhs) * as_float32(rhs)),
        }, // f32.mul
        0x95 => Value {
            ty: 1,
            bits: float_bits32(as_float32(lhs) / as_float32(rhs)),
        }, // f32.div
        0x96 => Value {
            ty: 1,
            bits: extrema(lhs, rhs, 32, false),
        }, // f32.min
        0x97 => Value {
            ty: 1,
            bits: extrema(lhs, rhs, 32, true),
        }, // f32.max
        0x98 => Value {
            ty: 1,
            bits: (lhs & 0x7fffffff) | (rhs & 0x80000000usize),
        }, // f32.copysign
        0x99 => Value {
            ty: 1,
            bits: lhs & 0x7fffffffffffffffusize,
        }, // f64.abs
        0x9a => Value {
            ty: 1,
            bits: lhs ^ 0x8000000000000000usize,
        }, // f64.neg
        0x9b => Value {
            ty: 1,
            bits: float_bits64(as_float64(lhs).ceil()),
        }, // f64.ceil
        0x9c => Value {
            ty: 1,
            bits: float_bits64(as_float64(lhs).floor()),
        }, // f64.floor
        0x9d => Value {
            ty: 1,
            bits: float_bits64(as_float64(lhs).trunc()),
        }, // f64.trunc
        0x9e => Value {
            ty: 1,
            bits: nearest(lhs, 52, 11),
        }, // f64.nearest
        0x9f => Value {
            ty: 1,
            bits: float_bits64(as_float64(lhs).sqrt()),
        }, // f64.sqrt
        0xa0 => Value {
            ty: 1,
            bits: float_bits64(as_float64(lhs) + as_float64(rhs)),
        }, // f64.add
        0xa1 => Value {
            ty: 1,
            bits: float_bits64(as_float64(lhs) - as_float64(rhs)),
        }, // f64.sub
        0xa2 => Value {
            ty: 1,
            bits: float_bits64(as_float64(lhs) * as_float64(rhs)),
        }, // f64.mul
        0xa3 => Value {
            ty: 1,
            bits: float_bits64(as_float64(lhs) / as_float64(rhs)),
        }, // f64.div
        0xa4 => Value {
            ty: 1,
            bits: extrema(lhs, rhs, 64, false),
        }, // f64.min
        0xa5 => Value {
            ty: 1,
            bits: extrema(lhs, rhs, 64, true),
        }, // f64.max
        0xa6 => Value {
            ty: 1,
            bits: (lhs & 0x7fffffffffffffffusize) | (rhs & 0x8000000000000000usize),
        }, // f64.copysign
        0xa7 => Value {
            ty: 1,
            bits: lhs & 0xffffffffusize,
        }, // i32.wrap_i64
        0xa8 => to_integer(as_float32(lhs) as f64, true, false), // i32.trunc_f32_s
        0xa9 => to_integer(as_float32(lhs) as f64, false, false), // i32.trunc_f32_u
        0xaa => to_integer(as_float64(lhs), true, false), // i32.trunc_f64_s
        0xab => to_integer(as_float64(lhs), false, false), // i32.trunc_f64_u
        0xac => Value {
            ty: 1,
            bits: if lhs >= 0x80000000 {
                lhs | 0xffffffff00000000usize
            } else {
                lhs
            },
        }, // i64.extend_i32_s
        0xad => Value { ty: 1, bits: lhs },            // i64.extend_i32_u
        0xae => to_integer(as_float32(lhs) as f64, true, true), // i64.trunc_f32_s
        0xaf => to_integer(as_float32(lhs) as f64, false, true), // i64.trunc_f32_u
        0xb0 => to_integer(as_float64(lhs), true, true), // i64.trunc_f64_s
        0xb1 => to_integer(as_float64(lhs), false, true), // i64.trunc_f64_u
        0xb2 => Value {
            ty: 1,
            bits: float_bits32(lhs as i32 as f32),
        }, // f32.convert_i32_s
        0xb3 => Value {
            ty: 1,
            bits: float_bits32(lhs as u32 as f32),
        }, // f32.convert_i32_u
        0xb4 => Value {
            ty: 1,
            bits: float_bits32(lhs as i64 as f32),
        }, // f32.convert_i64_s
        0xb5 => Value {
            ty: 1,
            bits: float_bits32(lhs as u64 as f32),
        }, // f32.convert_i64_u
        0xb6 => Value {
            ty: 1,
            bits: float_bits32(as_float64(lhs) as f32),
        }, // f32.demote_f64
        0xb7 => Value {
            ty: 1,
            bits: float_bits64(lhs as i32 as f64),
        }, // f64.convert_i32_s
        0xb8 => Value {
            ty: 1,
            bits: float_bits64(lhs as u32 as f64),
        }, // f64.convert_i32_u
        0xb9 => Value {
            ty: 1,
            bits: float_bits64(lhs as i64 as f64),
        }, // f64.convert_i64_s
        0xba => Value {
            ty: 1,
            bits: float_bits64(lhs as u64 as f64),
        }, // f64.convert_i64_u
        0xbb => Value {
            ty: 1,
            bits: float_bits64(as_float32(lhs) as f64),
        }, // f64.promote_f32
        0xbc => Value { ty: 1, bits: lhs },            // i32.reinterpret_f32
        0xbd => Value { ty: 1, bits: lhs },            // i64.reinterpret_f64
        0xbe => Value { ty: 1, bits: lhs },            // f32.reinterpret_i32
        0xbf => Value { ty: 1, bits: lhs },            // f64.reinterpret_i64
        _ => Value { ty: 0, bits: 0 },
    }
}
