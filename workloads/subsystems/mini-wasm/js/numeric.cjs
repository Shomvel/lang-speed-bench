"use strict";
const { TRAP, INVALID } = require("./binary.cjs");
const scratch = new DataView(new ArrayBuffer(8));
function as32(x) {
  scratch.setUint32(0, x);
  return scratch.getFloat32(0);
}
function as64(x) {
  scratch.setBigUint64(0, x);
  return scratch.getFloat64(0);
}
function bits32(x) {
  if (Number.isNaN(x)) return 0x7fc00000;
  scratch.setFloat32(0, x);
  return scratch.getUint32(0);
}
function bits64(x) {
  if (Number.isNaN(x)) return 0x7ff8000000000000n;
  scratch.setFloat64(0, x);
  return scratch.getBigUint64(0);
}
function unsigned(x) {
  return BigInt.asUintN(64, x);
}
function signed(x) {
  return BigInt.asIntN(64, x);
}

function truncate(value, isSigned, wide) {
  const x = Math.trunc(value),
    bound = wide ? 2 ** 63 : 2 ** 31;
  if (!(x >= (isSigned ? -bound : 0) && x < (isSigned ? bound : 2 * bound)))
    throw TRAP;
  return wide ? unsigned(BigInt(x)) : x >>> 0;
}
function nearest(x) {
  if (!Number.isFinite(x) || Number.isInteger(x)) return x;
  const lower = Math.floor(x),
    distance = x - lower;
  const up = distance > 0.5 || (distance === 0.5 && lower % 2 !== 0);
  const y = up ? lower + 1 : lower;
  return y === 0 && x < 0 ? -0 : y;
}

// Retain a sticky bit below the rounding position. Converting an arbitrary
// i64 to Number first can round to a midpoint between adjacent f32 values.
function intToFloat32(x) {
  const negative = x < 0n;
  let mag = negative ? -x : x;
  if (mag >= 1n << 53n) mag = (mag & ~2047n) | (mag & 2047n ? 2048n : 0n);
  return bits32(Number(negative ? -mag : mag));
}
function popcount(x) {
  x = x - ((x >>> 1) & 0x55555555);
  x = (x & 0x33333333) + ((x >>> 2) & 0x33333333);
  return Math.imul((x + (x >>> 4)) & 0x0f0f0f0f, 0x01010101) >>> 24;
}
function ctz(x) {
  return x ? 31 - Math.clz32(x & -x) : 32;
}
function low(x) {
  return Number(BigInt.asUintN(32, x));
}
function high(x) {
  return Number(x >> 32n);
}

module.exports = function numeric(op, a, b) {
  switch (op) {
    case 0x45:
      return Number(a === 0);
    case 0x46:
      return Number(a === b);
    case 0x47:
      return Number(a !== b);
    case 0x48:
      return Number((a | 0) < (b | 0));
    case 0x49:
      return Number(a < b);
    case 0x4a:
      return Number((a | 0) > (b | 0));
    case 0x4b:
      return Number(a > b);
    case 0x4c:
      return Number((a | 0) <= (b | 0));
    case 0x4d:
      return Number(a <= b);
    case 0x4e:
      return Number((a | 0) >= (b | 0));
    case 0x4f:
      return Number(a >= b);
    case 0x50:
      return Number(a === 0n);
    case 0x51:
      return Number(a === b);
    case 0x52:
      return Number(a !== b);
    case 0x53:
      return Number(signed(a) < signed(b));
    case 0x54:
      return Number(a < b);
    case 0x55:
      return Number(signed(a) > signed(b));
    case 0x56:
      return Number(a > b);
    case 0x57:
      return Number(signed(a) <= signed(b));
    case 0x58:
      return Number(a <= b);
    case 0x59:
      return Number(signed(a) >= signed(b));
    case 0x5a:
      return Number(a >= b);
    case 0x5b:
      return Number(as32(a) === as32(b));
    case 0x5c:
      return Number(as32(a) !== as32(b));
    case 0x5d:
      return Number(as32(a) < as32(b));
    case 0x5e:
      return Number(as32(a) > as32(b));
    case 0x5f:
      return Number(as32(a) <= as32(b));
    case 0x60:
      return Number(as32(a) >= as32(b));
    case 0x61:
      return Number(as64(a) === as64(b));
    case 0x62:
      return Number(as64(a) !== as64(b));
    case 0x63:
      return Number(as64(a) < as64(b));
    case 0x64:
      return Number(as64(a) > as64(b));
    case 0x65:
      return Number(as64(a) <= as64(b));
    case 0x66:
      return Number(as64(a) >= as64(b));
    case 0x67:
      return Math.clz32(a);
    case 0x68:
      return ctz(a);
    case 0x69:
      return popcount(a);
    case 0x6a:
      return (a + b) >>> 0;
    case 0x6b:
      return (a - b) >>> 0;
    case 0x6c:
      return Math.imul(a, b) >>> 0;
    case 0x6d:
      if (!b || (a === 0x80000000 && b === 0xffffffff)) throw TRAP;
      return ((a | 0) / (b | 0)) >>> 0;
    case 0x6e:
      if (!b) throw TRAP;
      return (a / b) >>> 0;
    case 0x6f:
      if (!b) throw TRAP;
      return (a | 0) % (b | 0) >>> 0;
    case 0x70:
      if (!b) throw TRAP;
      return a % b;
    case 0x71:
      return (a & b) >>> 0;
    case 0x72:
      return (a | b) >>> 0;
    case 0x73:
      return (a ^ b) >>> 0;
    case 0x74:
      return (a << b) >>> 0;
    case 0x75:
      return (a >> b) >>> 0;
    case 0x76:
      return a >>> b;
    case 0x77:
      return ((a << b) | (a >>> -b)) >>> 0;
    case 0x78:
      return ((a >>> b) | (a << -b)) >>> 0;
    case 0x79:
      return BigInt(high(a) ? Math.clz32(high(a)) : 32 + Math.clz32(low(a)));
    case 0x7a:
      return BigInt(low(a) ? ctz(low(a)) : 32 + ctz(high(a)));
    case 0x7b:
      return BigInt(popcount(low(a)) + popcount(high(a)));
    case 0x7c:
      return unsigned(a + b);
    case 0x7d:
      return unsigned(a - b);
    case 0x7e:
      return unsigned(a * b);
    case 0x7f:
      if (!b || (a === 0x8000000000000000n && b === 0xffffffffffffffffn))
        throw TRAP;
      return unsigned(signed(a) / signed(b));
    case 0x80:
      if (!b) throw TRAP;
      return a / b;
    case 0x81:
      if (!b) throw TRAP;
      return unsigned(signed(a) % signed(b));
    case 0x82:
      if (!b) throw TRAP;
      return a % b;
    case 0x83:
      return a & b;
    case 0x84:
      return a | b;
    case 0x85:
      return a ^ b;
    case 0x86:
      return unsigned(a << (b & 63n));
    case 0x87:
      return unsigned(signed(a) >> (b & 63n));
    case 0x88:
      return a >> (b & 63n);
    case 0x89:
      return unsigned((a << (b & 63n)) | (a >> (-b & 63n)));
    case 0x8a:
      return unsigned((a >> (b & 63n)) | (a << (-b & 63n)));
    case 0x8b:
      return a & 0x7fffffff;
    case 0x8c:
      return (a ^ 0x80000000) >>> 0;
    case 0x8d:
      return bits32(Math.ceil(as32(a)));
    case 0x8e:
      return bits32(Math.floor(as32(a)));
    case 0x8f:
      return bits32(Math.trunc(as32(a)));
    case 0x90:
      return bits32(nearest(as32(a)));
    case 0x91:
      return bits32(Math.sqrt(as32(a)));
    case 0x92:
      return bits32(as32(a) + as32(b));
    case 0x93:
      return bits32(as32(a) - as32(b));
    case 0x94:
      return bits32(as32(a) * as32(b));
    case 0x95:
      return bits32(as32(a) / as32(b));
    case 0x96:
      return bits32(Math.min(as32(a), as32(b)));
    case 0x97:
      return bits32(Math.max(as32(a), as32(b)));
    case 0x98:
      return ((a & 0x7fffffff) | (b & 0x80000000)) >>> 0;
    case 0x99:
      return a & 0x7fffffffffffffffn;
    case 0x9a:
      return a ^ 0x8000000000000000n;
    case 0x9b:
      return bits64(Math.ceil(as64(a)));
    case 0x9c:
      return bits64(Math.floor(as64(a)));
    case 0x9d:
      return bits64(Math.trunc(as64(a)));
    case 0x9e:
      return bits64(nearest(as64(a)));
    case 0x9f:
      return bits64(Math.sqrt(as64(a)));
    case 0xa0:
      return bits64(as64(a) + as64(b));
    case 0xa1:
      return bits64(as64(a) - as64(b));
    case 0xa2:
      return bits64(as64(a) * as64(b));
    case 0xa3:
      return bits64(as64(a) / as64(b));
    case 0xa4:
      return bits64(Math.min(as64(a), as64(b)));
    case 0xa5:
      return bits64(Math.max(as64(a), as64(b)));
    case 0xa6:
      return (a & 0x7fffffffffffffffn) | (b & 0x8000000000000000n);
    case 0xa7:
      return low(a);
    case 0xa8:
    case 0xa9:
      return truncate(as32(a), op === 0xa8, false);
    case 0xaa:
    case 0xab:
      return truncate(as64(a), op === 0xaa, false);
    case 0xac:
      return unsigned(BigInt(a | 0));
    case 0xad:
      return BigInt(a);
    case 0xae:
    case 0xaf:
      return truncate(as32(a), op === 0xae, true);
    case 0xb0:
    case 0xb1:
      return truncate(as64(a), op === 0xb0, true);
    case 0xb2:
      return bits32(a | 0);
    case 0xb3:
      return bits32(a);
    case 0xb4:
      return intToFloat32(signed(a));
    case 0xb5:
      return intToFloat32(a);
    case 0xb6:
      return bits32(as64(a));
    case 0xb7:
      return bits64(a | 0);
    case 0xb8:
      return bits64(a);
    case 0xb9:
      return bits64(Number(signed(a)));
    case 0xba:
      return bits64(Number(a));
    case 0xbb:
      return bits64(as32(a));
    case 0xbc:
    case 0xbd:
    case 0xbe:
    case 0xbf:
      return a;
    default:
      throw INVALID;
  }
};
