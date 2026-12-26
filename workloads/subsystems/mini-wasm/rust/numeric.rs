use super::*;

fn as_float32(x: u64) -> f32 {
    f32::from_bits(x as u32)
}
fn float_bits32(x: f32) -> u64 {
    if x.is_nan() {
        return 0x7fc0_0000;
    }
    x.to_bits() as u64
}

fn as_float64(x: u64) -> f64 {
    f64::from_bits(x)
}
fn float_bits64(x: f64) -> u64 {
    if x.is_nan() {
        return 0x7ff8_0000_0000_0000;
    }
    x.to_bits()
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
        x as i64 as u64
    } else {
        x as u64
    };
    Value {
        ty: 1,
        bits: if wide { bits } else { bits & 0xffff_ffff },
    }
}

fn nearest(bits: u64, fraction: u32, exponent: u32) -> u64 {
    // Round the significand to nearest, ties to even; retain the sign of a zero result.
    let bias: u64 = (1u64 << (exponent - 1)) - 1;
    let sign: u64 = 1u64 << (fraction + exponent);
    let magnitude: u64 = bits & (sign - 1);
    let exp: u64 = magnitude >> fraction;
    if exp > (2 * bias) {
        if (magnitude & ((1u64 << fraction) - 1)) != 0 {
            return if fraction == 23 {
                0x7fc0_0000
            } else {
                0x7ff8_0000_0000_0000
            };
        }
        return bits;
    }
    if exp >= (bias + fraction as u64) {
        return bits;
    }
    if exp < bias {
        if magnitude <= ((bias - 1) << fraction) {
            return bits & sign;
        }
        return (bits & sign) | (bias << fraction);
    }
    let unit: u64 = 1u64 << ((bias + fraction as u64) - exp);
    let tail: u64 = bits & (unit - 1);
    let mut integral: u64 = bits - tail;
    if tail > (unit / 2) || (tail == (unit / 2) && (integral & unit) != 0) {
        integral += unit;
    }
    integral
}

fn extrema(a: u64, b: u64, width: u32, biggest: bool) -> u64 {
    // The bitwise ordering is monotone within a sign, reversed for negative numbers.
    let sign: u64 = 1u64 << (width - 1);
    let infinity: u64 = if width == 32 {
        0x7f80_0000
    } else {
        0x7ff0_0000_0000_0000
    };
    if (a & (sign - 1)) > infinity || (b & (sign - 1)) > infinity {
        return if width == 32 {
            0x7fc0_0000
        } else {
            0x7ff8_0000_0000_0000
        };
    }
    let less: bool = if ((a ^ b) & sign) != 0 {
        a >= sign
    } else if a >= sign {
        a > b
    } else {
        a < b
    };
    if less != biggest {
        a
    } else {
        b
    }
}

pub(super) fn wasm_numeric(opcode: u8, lhs: u64, rhs: u64) -> Value {
    match opcode {
        0x45 => Value { ty: 1, bits: ((lhs as u32) == 0) as u64 },
        0x46 => Value { ty: 1, bits: ((lhs as u32) == (rhs as u32)) as u64 },
        0x47 => Value { ty: 1, bits: ((lhs as u32) != (rhs as u32)) as u64 },
        0x48 => Value { ty: 1, bits: ((lhs as i32) < (rhs as i32)) as u64 },
        0x49 => Value { ty: 1, bits: ((lhs as u32) < (rhs as u32)) as u64 },
        0x4a => Value { ty: 1, bits: ((lhs as i32) > (rhs as i32)) as u64 },
        0x4b => Value { ty: 1, bits: ((lhs as u32) > (rhs as u32)) as u64 },
        0x4c => Value { ty: 1, bits: ((lhs as i32) <= (rhs as i32)) as u64 },
        0x4d => Value { ty: 1, bits: ((lhs as u32) <= (rhs as u32)) as u64 },
        0x4e => Value { ty: 1, bits: ((lhs as i32) >= (rhs as i32)) as u64 },
        0x4f => Value { ty: 1, bits: ((lhs as u32) >= (rhs as u32)) as u64 },
        0x50 => Value { ty: 1, bits: (lhs == 0) as u64 },
        0x51 => Value { ty: 1, bits: (lhs == rhs) as u64 },
        0x52 => Value { ty: 1, bits: (lhs != rhs) as u64 },
        0x53 => Value { ty: 1, bits: ((lhs as i64) < (rhs as i64)) as u64 },
        0x54 => Value { ty: 1, bits: (lhs < rhs) as u64 },
        0x55 => Value { ty: 1, bits: ((lhs as i64) > (rhs as i64)) as u64 },
        0x56 => Value { ty: 1, bits: (lhs > rhs) as u64 },
        0x57 => Value { ty: 1, bits: ((lhs as i64) <= (rhs as i64)) as u64 },
        0x58 => Value { ty: 1, bits: (lhs <= rhs) as u64 },
        0x59 => Value { ty: 1, bits: ((lhs as i64) >= (rhs as i64)) as u64 },
        0x5a => Value { ty: 1, bits: (lhs >= rhs) as u64 },
        0x5b => Value { ty: 1, bits: (as_float32(lhs) == as_float32(rhs)) as u64 },
        0x5c => Value { ty: 1, bits: (as_float32(lhs) != as_float32(rhs)) as u64 },
        0x5d => Value { ty: 1, bits: (as_float32(lhs) < as_float32(rhs)) as u64 },
        0x5e => Value { ty: 1, bits: (as_float32(lhs) > as_float32(rhs)) as u64 },
        0x5f => Value { ty: 1, bits: (as_float32(lhs) <= as_float32(rhs)) as u64 },
        0x60 => Value { ty: 1, bits: (as_float32(lhs) >= as_float32(rhs)) as u64 },
        0x61 => Value { ty: 1, bits: (as_float64(lhs) == as_float64(rhs)) as u64 },
        0x62 => Value { ty: 1, bits: (as_float64(lhs) != as_float64(rhs)) as u64 },
        0x63 => Value { ty: 1, bits: (as_float64(lhs) < as_float64(rhs)) as u64 },
        0x64 => Value { ty: 1, bits: (as_float64(lhs) > as_float64(rhs)) as u64 },
        0x65 => Value { ty: 1, bits: (as_float64(lhs) <= as_float64(rhs)) as u64 },
        0x66 => Value { ty: 1, bits: (as_float64(lhs) >= as_float64(rhs)) as u64 },
        0x67 => Value { ty: 1, bits: (lhs as u32).leading_zeros() as u64 },
        0x68 => Value { ty: 1, bits: (lhs as u32).trailing_zeros() as u64 },
        0x69 => Value { ty: 1, bits: (lhs as u32).count_ones() as u64 },
        0x6a => Value { ty: 1, bits: (lhs as u32).wrapping_add(rhs as u32) as u64 },
        0x6b => Value { ty: 1, bits: (lhs as u32).wrapping_sub(rhs as u32) as u64 },
        0x6c => Value { ty: 1, bits: (lhs as u32).wrapping_mul(rhs as u32) as u64 },
        0x6d => {
            let a = lhs as i32;
            let b = rhs as i32;
            if b == 0 || (a == i32::MIN && b == -1) {
                Value { ty: 0, bits: 0 }
            } else {
                Value { ty: 1, bits: a.wrapping_div(b) as u32 as u64 }
            }
        }
        0x6e => {
            let a = lhs as u32;
            let b = rhs as u32;
            if b == 0 {
                Value { ty: 0, bits: 0 }
            } else {
                Value { ty: 1, bits: (a / b) as u64 }
            }
        }
        0x6f => {
            let a = lhs as i32;
            let b = rhs as i32;
            if b == 0 {
                Value { ty: 0, bits: 0 }
            } else if b == -1 {
                Value { ty: 1, bits: 0 }
            } else {
                Value { ty: 1, bits: a.wrapping_rem(b) as u32 as u64 }
            }
        }
        0x70 => {
            let a = lhs as u32;
            let b = rhs as u32;
            if b == 0 {
                Value { ty: 0, bits: 0 }
            } else {
                Value { ty: 1, bits: (a % b) as u64 }
            }
        }
        0x71 => Value { ty: 1, bits: lhs & rhs },
        0x72 => Value { ty: 1, bits: lhs | rhs },
        0x73 => Value { ty: 1, bits: lhs ^ rhs },
        0x74 => Value { ty: 1, bits: (lhs as u32).wrapping_shl(rhs as u32) as u64 },
        0x75 => Value { ty: 1, bits: (lhs as i32).wrapping_shr(rhs as u32) as u32 as u64 },
        0x76 => Value { ty: 1, bits: (lhs as u32).wrapping_shr(rhs as u32) as u64 },
        0x77 => Value { ty: 1, bits: (lhs as u32).rotate_left(rhs as u32) as u64 },
        0x78 => Value { ty: 1, bits: (lhs as u32).rotate_right(rhs as u32) as u64 },
        0x79 => Value { ty: 1, bits: lhs.leading_zeros() as u64 },
        0x7a => Value { ty: 1, bits: lhs.trailing_zeros() as u64 },
        0x7b => Value { ty: 1, bits: lhs.count_ones() as u64 },
        0x7c => Value { ty: 1, bits: lhs.wrapping_add(rhs) },
        0x7d => Value { ty: 1, bits: lhs.wrapping_sub(rhs) },
        0x7e => Value { ty: 1, bits: lhs.wrapping_mul(rhs) },
        0x7f => {
            let a = lhs as i64;
            let b = rhs as i64;
            if b == 0 || (a == i64::MIN && b == -1) {
                Value { ty: 0, bits: 0 }
            } else {
                Value { ty: 1, bits: a.wrapping_div(b) as u64 }
            }
        }
        0x80 => {
            if rhs == 0 {
                Value { ty: 0, bits: 0 }
            } else {
                Value { ty: 1, bits: lhs / rhs }
            }
        }
        0x81 => {
            let a = lhs as i64;
            let b = rhs as i64;
            if b == 0 {
                Value { ty: 0, bits: 0 }
            } else if b == -1 {
                Value { ty: 1, bits: 0 }
            } else {
                Value { ty: 1, bits: a.wrapping_rem(b) as u64 }
            }
        }
        0x82 => {
            if rhs == 0 {
                Value { ty: 0, bits: 0 }
            } else {
                Value { ty: 1, bits: lhs % rhs }
            }
        }
        0x83 => Value { ty: 1, bits: lhs & rhs },
        0x84 => Value { ty: 1, bits: lhs | rhs },
        0x85 => Value { ty: 1, bits: lhs ^ rhs },
        0x86 => Value { ty: 1, bits: lhs.wrapping_shl(rhs as u32) },
        0x87 => Value { ty: 1, bits: (lhs as i64).wrapping_shr(rhs as u32) as u64 },
        0x88 => Value { ty: 1, bits: lhs.wrapping_shr(rhs as u32) },
        0x89 => Value { ty: 1, bits: lhs.rotate_left(rhs as u32) },
        0x8a => Value { ty: 1, bits: lhs.rotate_right(rhs as u32) },
        0x8b => Value { ty: 1, bits: lhs & 0x7fff_ffff },
        0x8c => Value { ty: 1, bits: lhs ^ 0x8000_0000 },
        0x8d => Value { ty: 1, bits: float_bits32(as_float32(lhs).ceil()) },
        0x8e => Value { ty: 1, bits: float_bits32(as_float32(lhs).floor()) },
        0x8f => Value { ty: 1, bits: float_bits32(as_float32(lhs).trunc()) },
        0x90 => Value { ty: 1, bits: nearest(lhs, 23, 8) },
        0x91 => Value { ty: 1, bits: float_bits32(as_float32(lhs).sqrt()) },
        0x92 => Value { ty: 1, bits: float_bits32(as_float32(lhs) + as_float32(rhs)) },
        0x93 => Value { ty: 1, bits: float_bits32(as_float32(lhs) - as_float32(rhs)) },
        0x94 => Value { ty: 1, bits: float_bits32(as_float32(lhs) * as_float32(rhs)) },
        0x95 => Value { ty: 1, bits: float_bits32(as_float32(lhs) / as_float32(rhs)) },
        0x96 => Value { ty: 1, bits: extrema(lhs, rhs, 32, false) },
        0x97 => Value { ty: 1, bits: extrema(lhs, rhs, 32, true) },
        0x98 => Value { ty: 1, bits: (lhs & 0x7fff_ffff) | (rhs & 0x8000_0000) },
        0x99 => Value { ty: 1, bits: lhs & 0x7fff_ffff_ffff_ffff },
        0x9a => Value { ty: 1, bits: lhs ^ 0x8000_0000_0000_0000 },
        0x9b => Value { ty: 1, bits: float_bits64(as_float64(lhs).ceil()) },
        0x9c => Value { ty: 1, bits: float_bits64(as_float64(lhs).floor()) },
        0x9d => Value { ty: 1, bits: float_bits64(as_float64(lhs).trunc()) },
        0x9e => Value { ty: 1, bits: nearest(lhs, 52, 11) },
        0x9f => Value { ty: 1, bits: float_bits64(as_float64(lhs).sqrt()) },
        0xa0 => Value { ty: 1, bits: float_bits64(as_float64(lhs) + as_float64(rhs)) },
        0xa1 => Value { ty: 1, bits: float_bits64(as_float64(lhs) - as_float64(rhs)) },
        0xa2 => Value { ty: 1, bits: float_bits64(as_float64(lhs) * as_float64(rhs)) },
        0xa3 => Value { ty: 1, bits: float_bits64(as_float64(lhs) / as_float64(rhs)) },
        0xa4 => Value { ty: 1, bits: extrema(lhs, rhs, 64, false) },
        0xa5 => Value { ty: 1, bits: extrema(lhs, rhs, 64, true) },
        0xa6 => Value { ty: 1, bits: (lhs & 0x7fff_ffff_ffff_ffff) | (rhs & 0x8000_0000_0000_0000) },
        0xa7 => Value { ty: 1, bits: lhs as u32 as u64 },
        0xa8 => to_integer(as_float32(lhs) as f64, true, false),
        0xa9 => to_integer(as_float32(lhs) as f64, false, false),
        0xaa => to_integer(as_float64(lhs), true, false),
        0xab => to_integer(as_float64(lhs), false, false),
        0xac => Value { ty: 1, bits: lhs as i32 as i64 as u64 },
        0xad => Value { ty: 1, bits: lhs },
        0xae => to_integer(as_float32(lhs) as f64, true, true),
        0xaf => to_integer(as_float32(lhs) as f64, false, true),
        0xb0 => to_integer(as_float64(lhs), true, true),
        0xb1 => to_integer(as_float64(lhs), false, true),
        0xb2 => Value { ty: 1, bits: float_bits32(lhs as i32 as f32) },
        0xb3 => Value { ty: 1, bits: float_bits32(lhs as u32 as f32) },
        0xb4 => Value { ty: 1, bits: float_bits32(lhs as i64 as f32) },
        0xb5 => Value { ty: 1, bits: float_bits32(lhs as f32) },
        0xb6 => Value { ty: 1, bits: float_bits32(as_float64(lhs) as f32) },
        0xb7 => Value { ty: 1, bits: float_bits64(lhs as i32 as f64) },
        0xb8 => Value { ty: 1, bits: float_bits64(lhs as u32 as f64) },
        0xb9 => Value { ty: 1, bits: float_bits64(lhs as i64 as f64) },
        0xba => Value { ty: 1, bits: float_bits64(lhs as f64) },
        0xbb => Value { ty: 1, bits: float_bits64(as_float32(lhs) as f64) },
        0xbc..=0xbf => Value { ty: 1, bits: lhs },
        _ => Value { ty: 0, bits: 0 },
    }
}
