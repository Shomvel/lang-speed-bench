#include "model.hpp"

namespace mini_wasm {

static float as_float32(uint64_t x) { return std::bit_cast<float>(static_cast<uint32_t>(x)); }
static uint64_t float_bits32(float x) {
    if (std::isnan(x))
        return 0x7fc00000;
    return std::bit_cast<uint32_t>(x);
}

static double as_float64(uint64_t x) { return std::bit_cast<double>(x); }
static uint64_t float_bits64(double x) {
    if (std::isnan(x))
        return 0x7ff8000000000000ULL;
    return std::bit_cast<uint64_t>(x);
}

static Value to_integer(double value, bool signed_value, bool wide) {
    double x = std::trunc(value);
    double bound = wide ? 9223372036854775808.0 : 2147483648.0;
    double low = signed_value ? -bound : 0.0;
    double high = signed_value ? bound : 2.0 * bound;
    if (!(x >= low && x < high))
        return {0, 0};
    uint64_t bits =
        signed_value ? static_cast<uint64_t>(static_cast<int64_t>(x)) : static_cast<uint64_t>(x);
    return {1, wide ? bits : bits & 0xffffffffULL};
}

static uint64_t nearest(uint64_t bits, uint64_t fraction, uint64_t exponent) {
    // Round the significand to nearest, ties to even; retain the sign of a zero result.
    uint64_t bias = ((1ULL << (exponent - 1)) - 1);
    uint64_t sign = (1ULL << (fraction + exponent));
    uint64_t magnitude = (bits & (sign - 1));
    uint64_t exp = (magnitude >> fraction);
    if (exp > (2 * bias)) {
        if ((magnitude & ((1ULL << fraction) - 1)) != 0) {
            return (fraction == 23 ? 0x7fc00000 : 0x7ff8000000000000ULL);
        }
        return bits;
    }
    if (exp >= (bias + fraction)) {
        return bits;
    }
    if (exp < bias) {
        if (magnitude <= ((bias - 1) << fraction)) {
            return (bits & sign);
        }
        return ((bits & sign) | (bias << fraction));
    }
    uint64_t unit = (1ULL << ((bias + fraction) - exp));
    uint64_t tail = (bits & (unit - 1));
    uint64_t integral = (bits - tail);
    if ((tail > (unit / 2) || (tail == (unit / 2) && (integral & unit) != 0))) {
        integral += unit;
    }
    return integral;
}

static uint64_t extrema(uint64_t a, uint64_t b, uint64_t width, bool biggest) {
    // The bitwise ordering is monotone within a sign, reversed for negative numbers.
    uint64_t sign = (1ULL << (width - 1));
    uint64_t infinity = (width == 32 ? 0x7f800000 : 0x7ff0000000000000ULL);
    if (((a & (sign - 1)) > infinity || (b & (sign - 1)) > infinity)) {
        return (width == 32 ? 0x7fc00000 : 0x7ff8000000000000ULL);
    }
    bool less = (((a ^ b) & sign) != 0 ? a >= sign : (a >= sign ? a > b : a < b));
    return (less != biggest ? a : b);
}

Value wasm_numeric(uint8_t opcode, uint64_t lhs, uint64_t rhs) {
    switch (opcode) {
    case 0x45:
        return Value{1, static_cast<uint64_t>(static_cast<uint32_t>(lhs) == 0)}; // i32.eqz
    case 0x46:
        return Value{1, static_cast<uint64_t>(static_cast<uint32_t>(lhs) ==
                                              static_cast<uint32_t>(rhs))}; // i32.eq
    case 0x47:
        return Value{1, static_cast<uint64_t>(static_cast<uint32_t>(lhs) !=
                                              static_cast<uint32_t>(rhs))}; // i32.ne
    case 0x48:
        return Value{1, static_cast<uint64_t>(static_cast<int32_t>(lhs) <
                                              static_cast<int32_t>(rhs))}; // i32.lt_s
    case 0x49:
        return Value{1, static_cast<uint64_t>(static_cast<uint32_t>(lhs) <
                                              static_cast<uint32_t>(rhs))}; // i32.lt_u
    case 0x4a:
        return Value{1, static_cast<uint64_t>(static_cast<int32_t>(lhs) >
                                              static_cast<int32_t>(rhs))}; // i32.gt_s
    case 0x4b:
        return Value{1, static_cast<uint64_t>(static_cast<uint32_t>(lhs) >
                                              static_cast<uint32_t>(rhs))}; // i32.gt_u
    case 0x4c:
        return Value{1, static_cast<uint64_t>(static_cast<int32_t>(lhs) <=
                                              static_cast<int32_t>(rhs))}; // i32.le_s
    case 0x4d:
        return Value{1, static_cast<uint64_t>(static_cast<uint32_t>(lhs) <=
                                              static_cast<uint32_t>(rhs))}; // i32.le_u
    case 0x4e:
        return Value{1, static_cast<uint64_t>(static_cast<int32_t>(lhs) >=
                                              static_cast<int32_t>(rhs))}; // i32.ge_s
    case 0x4f:
        return Value{1, static_cast<uint64_t>(static_cast<uint32_t>(lhs) >=
                                              static_cast<uint32_t>(rhs))}; // i32.ge_u
    case 0x50:
        return Value{1, static_cast<uint64_t>(lhs == 0)}; // i64.eqz
    case 0x51:
        return Value{1, static_cast<uint64_t>(lhs == rhs)}; // i64.eq
    case 0x52:
        return Value{1, static_cast<uint64_t>(lhs != rhs)}; // i64.ne
    case 0x53:
        return Value{1, static_cast<uint64_t>(static_cast<int64_t>(lhs) <
                                              static_cast<int64_t>(rhs))}; // i64.lt_s
    case 0x54:
        return Value{1, static_cast<uint64_t>(lhs < rhs)}; // i64.lt_u
    case 0x55:
        return Value{1, static_cast<uint64_t>(static_cast<int64_t>(lhs) >
                                              static_cast<int64_t>(rhs))}; // i64.gt_s
    case 0x56:
        return Value{1, static_cast<uint64_t>(lhs > rhs)}; // i64.gt_u
    case 0x57:
        return Value{1, static_cast<uint64_t>(static_cast<int64_t>(lhs) <=
                                              static_cast<int64_t>(rhs))}; // i64.le_s
    case 0x58:
        return Value{1, static_cast<uint64_t>(lhs <= rhs)}; // i64.le_u
    case 0x59:
        return Value{1, static_cast<uint64_t>(static_cast<int64_t>(lhs) >=
                                              static_cast<int64_t>(rhs))}; // i64.ge_s
    case 0x5a:
        return Value{1, static_cast<uint64_t>(lhs >= rhs)}; // i64.ge_u
    case 0x5b:
        return Value{1, static_cast<uint64_t>(as_float32(lhs) == as_float32(rhs))}; // f32.eq
    case 0x5c:
        return Value{1, static_cast<uint64_t>(as_float32(lhs) != as_float32(rhs))}; // f32.ne
    case 0x5d:
        return Value{1, static_cast<uint64_t>(as_float32(lhs) < as_float32(rhs))}; // f32.lt
    case 0x5e:
        return Value{1, static_cast<uint64_t>(as_float32(lhs) > as_float32(rhs))}; // f32.gt
    case 0x5f:
        return Value{1, static_cast<uint64_t>(as_float32(lhs) <= as_float32(rhs))}; // f32.le
    case 0x60:
        return Value{1, static_cast<uint64_t>(as_float32(lhs) >= as_float32(rhs))}; // f32.ge
    case 0x61:
        return Value{1, static_cast<uint64_t>(as_float64(lhs) == as_float64(rhs))}; // f64.eq
    case 0x62:
        return Value{1, static_cast<uint64_t>(as_float64(lhs) != as_float64(rhs))}; // f64.ne
    case 0x63:
        return Value{1, static_cast<uint64_t>(as_float64(lhs) < as_float64(rhs))}; // f64.lt
    case 0x64:
        return Value{1, static_cast<uint64_t>(as_float64(lhs) > as_float64(rhs))}; // f64.gt
    case 0x65:
        return Value{1, static_cast<uint64_t>(as_float64(lhs) <= as_float64(rhs))}; // f64.le
    case 0x66:
        return Value{1, static_cast<uint64_t>(as_float64(lhs) >= as_float64(rhs))}; // f64.ge
    case 0x67:
        return Value{1, static_cast<uint64_t>(std::countl_zero(static_cast<uint32_t>(lhs)))}; // i32.clz
    case 0x68:
        return Value{1, static_cast<uint64_t>(std::countr_zero(static_cast<uint32_t>(lhs)))}; // i32.ctz
    case 0x69:
        return Value{1, static_cast<uint64_t>(std::popcount(static_cast<uint32_t>(lhs)))}; // i32.popcnt
    case 0x6a:
        return Value{1, static_cast<uint32_t>(lhs) + static_cast<uint32_t>(rhs)}; // i32.add
    case 0x6b:
        return Value{1, static_cast<uint32_t>(lhs) - static_cast<uint32_t>(rhs)}; // i32.sub
    case 0x6c:
        return Value{1, static_cast<uint32_t>(lhs) * static_cast<uint32_t>(rhs)}; // i32.mul
    case 0x6d: { // i32.div_s
        int32_t a = static_cast<int32_t>(lhs);
        int32_t b = static_cast<int32_t>(rhs);
        if (b == 0 || (a == INT32_MIN && b == -1)) return Value{0, 0};
        return Value{1, static_cast<uint32_t>(a / b)};
    }
    case 0x6e: { // i32.div_u
        uint32_t a = static_cast<uint32_t>(lhs);
        uint32_t b = static_cast<uint32_t>(rhs);
        if (b == 0) return Value{0, 0};
        return Value{1, a / b};
    }
    case 0x6f: { // i32.rem_s
        int32_t a = static_cast<int32_t>(lhs);
        int32_t b = static_cast<int32_t>(rhs);
        if (b == 0) return Value{0, 0};
        if (b == -1) return Value{1, 0};
        return Value{1, static_cast<uint32_t>(a % b)};
    }
    case 0x70: { // i32.rem_u
        uint32_t a = static_cast<uint32_t>(lhs);
        uint32_t b = static_cast<uint32_t>(rhs);
        if (b == 0) return Value{0, 0};
        return Value{1, a % b};
    }
    case 0x71:
        return Value{1, lhs & rhs}; // i32.and
    case 0x72:
        return Value{1, lhs | rhs}; // i32.or
    case 0x73:
        return Value{1, lhs ^ rhs}; // i32.xor
    case 0x74:
        return Value{1, static_cast<uint32_t>(lhs) << (rhs & 31)}; // i32.shl
    case 0x75:
        return Value{1, static_cast<uint32_t>(static_cast<int32_t>(lhs) >> (rhs & 31))}; // i32.shr_s
    case 0x76:
        return Value{1, static_cast<uint32_t>(lhs) >> (rhs & 31)}; // i32.shr_u
    case 0x77:
        return Value{1, std::rotl(static_cast<uint32_t>(lhs), static_cast<int>(rhs & 31))}; // i32.rotl
    case 0x78:
        return Value{1, std::rotr(static_cast<uint32_t>(lhs), static_cast<int>(rhs & 31))}; // i32.rotr
    case 0x79:
        return Value{1, static_cast<uint64_t>(std::countl_zero(lhs))}; // i64.clz
    case 0x7a:
        return Value{1, static_cast<uint64_t>(std::countr_zero(lhs))}; // i64.ctz
    case 0x7b:
        return Value{1, static_cast<uint64_t>(std::popcount(lhs))}; // i64.popcnt
    case 0x7c:
        return Value{1, lhs + rhs}; // i64.add
    case 0x7d:
        return Value{1, lhs - rhs}; // i64.sub
    case 0x7e:
        return Value{1, lhs * rhs}; // i64.mul
    case 0x7f: { // i64.div_s
        int64_t a = static_cast<int64_t>(lhs);
        int64_t b = static_cast<int64_t>(rhs);
        if (b == 0 || (a == INT64_MIN && b == -1)) return Value{0, 0};
        return Value{1, static_cast<uint64_t>(a / b)};
    }
    case 0x80: // i64.div_u
        if (rhs == 0) return Value{0, 0};
        return Value{1, lhs / rhs};
    case 0x81: { // i64.rem_s
        int64_t a = static_cast<int64_t>(lhs);
        int64_t b = static_cast<int64_t>(rhs);
        if (b == 0) return Value{0, 0};
        if (b == -1) return Value{1, 0};
        return Value{1, static_cast<uint64_t>(a % b)};
    }
    case 0x82: // i64.rem_u
        if (rhs == 0) return Value{0, 0};
        return Value{1, lhs % rhs};
    case 0x83:
        return Value{1, lhs & rhs}; // i64.and
    case 0x84:
        return Value{1, lhs | rhs}; // i64.or
    case 0x85:
        return Value{1, lhs ^ rhs}; // i64.xor
    case 0x86:
        return Value{1, lhs << (rhs & 63)}; // i64.shl
    case 0x87:
        return Value{1, static_cast<uint64_t>(static_cast<int64_t>(lhs) >> (rhs & 63))}; // i64.shr_s
    case 0x88:
        return Value{1, lhs >> (rhs & 63)}; // i64.shr_u
    case 0x89:
        return Value{1, std::rotl(lhs, static_cast<int>(rhs & 63))}; // i64.rotl
    case 0x8a:
        return Value{1, std::rotr(lhs, static_cast<int>(rhs & 63))}; // i64.rotr
    case 0x8b:
        return Value{1, lhs & 0x7fffffff}; // f32.abs
    case 0x8c:
        return Value{1, lhs ^ 0x80000000ULL}; // f32.neg
    case 0x8d:
        return Value{1, float_bits32(std::ceil(as_float32(lhs)))}; // f32.ceil
    case 0x8e:
        return Value{1, float_bits32(std::floor(as_float32(lhs)))}; // f32.floor
    case 0x8f:
        return Value{1, float_bits32(std::trunc(as_float32(lhs)))}; // f32.trunc
    case 0x90:
        return Value{1, nearest(lhs, 23, 8)}; // f32.nearest
    case 0x91:
        return Value{1, float_bits32(std::sqrt(as_float32(lhs)))}; // f32.sqrt
    case 0x92:
        return Value{1, float_bits32(as_float32(lhs) + as_float32(rhs))}; // f32.add
    case 0x93:
        return Value{1, float_bits32(as_float32(lhs) - as_float32(rhs))}; // f32.sub
    case 0x94:
        return Value{1, float_bits32(as_float32(lhs) * as_float32(rhs))}; // f32.mul
    case 0x95:
        return Value{1, float_bits32(as_float32(lhs) / as_float32(rhs))}; // f32.div
    case 0x96:
        return Value{1, extrema(lhs, rhs, 32, false)}; // f32.min
    case 0x97:
        return Value{1, extrema(lhs, rhs, 32, true)}; // f32.max
    case 0x98:
        return Value{1, (lhs & 0x7fffffff) | (rhs & 0x80000000ULL)}; // f32.copysign
    case 0x99:
        return Value{1, lhs & 0x7fffffffffffffffULL}; // f64.abs
    case 0x9a:
        return Value{1, lhs ^ 0x8000000000000000ULL}; // f64.neg
    case 0x9b:
        return Value{1, float_bits64(std::ceil(as_float64(lhs)))}; // f64.ceil
    case 0x9c:
        return Value{1, float_bits64(std::floor(as_float64(lhs)))}; // f64.floor
    case 0x9d:
        return Value{1, float_bits64(std::trunc(as_float64(lhs)))}; // f64.trunc
    case 0x9e:
        return Value{1, nearest(lhs, 52, 11)}; // f64.nearest
    case 0x9f:
        return Value{1, float_bits64(std::sqrt(as_float64(lhs)))}; // f64.sqrt
    case 0xa0:
        return Value{1, float_bits64(as_float64(lhs) + as_float64(rhs))}; // f64.add
    case 0xa1:
        return Value{1, float_bits64(as_float64(lhs) - as_float64(rhs))}; // f64.sub
    case 0xa2:
        return Value{1, float_bits64(as_float64(lhs) * as_float64(rhs))}; // f64.mul
    case 0xa3:
        return Value{1, float_bits64(as_float64(lhs) / as_float64(rhs))}; // f64.div
    case 0xa4:
        return Value{1, extrema(lhs, rhs, 64, false)}; // f64.min
    case 0xa5:
        return Value{1, extrema(lhs, rhs, 64, true)}; // f64.max
    case 0xa6:
        return Value{1, (lhs & 0x7fffffffffffffffULL) | (rhs & 0x8000000000000000ULL)}; // f64.copysign
    case 0xa7:
        return Value{1, static_cast<uint32_t>(lhs)}; // i32.wrap_i64
    case 0xa8:
        return to_integer(static_cast<double>(as_float32(lhs)), true, false); // i32.trunc_f32_s
    case 0xa9:
        return to_integer(static_cast<double>(as_float32(lhs)), false, false); // i32.trunc_f32_u
    case 0xaa:
        return to_integer(as_float64(lhs), true, false); // i32.trunc_f64_s
    case 0xab:
        return to_integer(as_float64(lhs), false, false); // i32.trunc_f64_u
    case 0xac:
        return Value{1, static_cast<uint64_t>(static_cast<int64_t>(static_cast<int32_t>(lhs)))}; // i64.extend_i32_s
    case 0xad:
        return Value{1, lhs}; // i64.extend_i32_u
    case 0xae:
        return to_integer(static_cast<double>(as_float32(lhs)), true, true); // i64.trunc_f32_s
    case 0xaf:
        return to_integer(static_cast<double>(as_float32(lhs)), false, true); // i64.trunc_f32_u
    case 0xb0:
        return to_integer(as_float64(lhs), true, true); // i64.trunc_f64_s
    case 0xb1:
        return to_integer(as_float64(lhs), false, true); // i64.trunc_f64_u
    case 0xb2:
        return Value{1,
                     float_bits32(static_cast<float>(static_cast<int32_t>(lhs)))}; // f32.convert_i32_s
    case 0xb3:
        return Value{1,
                     float_bits32(static_cast<float>(static_cast<uint32_t>(lhs)))}; // f32.convert_i32_u
    case 0xb4:
        return Value{1,
                     float_bits32(static_cast<float>(static_cast<int64_t>(lhs)))}; // f32.convert_i64_s
    case 0xb5:
        return Value{1,
                     float_bits32(static_cast<float>(static_cast<uint64_t>(lhs)))}; // f32.convert_i64_u
    case 0xb6:
        return Value{1, float_bits32(static_cast<float>(as_float64(lhs)))}; // f32.demote_f64
    case 0xb7:
        return Value{1,
                     float_bits64(static_cast<double>(static_cast<int32_t>(lhs)))}; // f64.convert_i32_s
    case 0xb8:
        return Value{
            1, float_bits64(static_cast<double>(static_cast<uint32_t>(lhs)))}; // f64.convert_i32_u
    case 0xb9:
        return Value{1,
                     float_bits64(static_cast<double>(static_cast<int64_t>(lhs)))}; // f64.convert_i64_s
    case 0xba:
        return Value{
            1, float_bits64(static_cast<double>(static_cast<uint64_t>(lhs)))}; // f64.convert_i64_u
    case 0xbb:
        return Value{1, float_bits64(static_cast<double>(as_float32(lhs)))}; // f64.promote_f32
    case 0xbc:
    case 0xbd:
    case 0xbe:
    case 0xbf:
        return Value{1, lhs}; // reinterpret
    default:
        return Value{0, 0};
    }
}
} // namespace mini_wasm
