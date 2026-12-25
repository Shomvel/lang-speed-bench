"use strict";
const { isUtf8 } = require("node:buffer");
const I32 = 127,
  I64 = 126,
  F32 = 125,
  F64 = 124;
const PAGE = 65536,
  MAX_ARENA = 256 << 20,
  MAX_STACK = 262144,
  MAX_DEPTH = 1024;
const INVALID = 1,
  LINK = 2,
  TRAP = 3,
  EXHAUSTED = 4;
function check(valid) {
  if (!valid) throw INVALID;
}
function scalar(t) {
  return t >= F64 && t <= I32;
}
function wide(t) {
  return t === I64 || t === F64;
}
function sameType(a, b) {
  return a.result === b.result && a.params.equals(b.params);
}

class Reader {
  constructor(data) {
    this.data = data;
    this.pos = 0;
  }
  get remaining() {
    return this.data.length - this.pos;
  }
  next() {
    check(this.remaining > 0);
    return this.data[this.pos++];
  }
  take(n) {
    check(n <= this.remaining);
    const start = this.pos;
    this.pos += n;
    return this.data.subarray(start, this.pos);
  }
  word() {
    check(this.remaining >= 4);
    const x = this.data.readUInt32LE(this.pos);
    this.pos += 4;
    return x;
  }
  bits() {
    check(this.remaining >= 8);
    const x = this.data.readBigUInt64LE(this.pos);
    this.pos += 8;
    return x;
  }
  index(signed = false) {
    let value = 0;
    for (let shift = 0; shift < 32; shift += 7) {
      const octet = this.next(),
        part = octet & 127;
      if (shift === 28) check(signed ? part < 8 || part >= 120 : part < 16);
      value |= part << shift;
      if (octet < 128) {
        if (signed && part & 64 && shift < 28) value |= -1 << (shift + 7);
        return value >>> 0;
      }
    }
    throw INVALID;
  }
  ref(array) {
    const i = this.index();
    check(i < array.length);
    return array[i];
  }
  name(n) {
    const data = this.take(n);
    check(isUtf8(data));
    return data.toString("utf8");
  }

  literal(op) {
    if (op === 65) return this.index(true);
    if (op === 67) return this.word();
    if (op === 68) return this.bits();
    let value = 0n;
    for (let shift = 0n; shift < 64n; shift += 7n) {
      const octet = this.next(),
        part = octet & 127;
      if (shift === 63n) check(part === 0 || part === 127);
      value |= BigInt(part) << shift;
      if (octet < 128) {
        if (part & 64) value |= -1n << (shift + 7n);
        return BigInt.asUintN(64, value);
      }
    }
    throw INVALID;
  }
  signature() {
    check(this.next() === 96);
    const n = this.index();
    check(n <= 65536);
    const params = this.take(n);
    for (const t of params) check(scalar(t));
    const arity = this.index();
    check(arity <= 1);
    let result = 0;
    if (arity) {
      result = this.next();
      check(scalar(result));
    }
    return { params, result };
  }
}

module.exports = {
  Reader,
  check,
  scalar,
  wide,
  sameType,
  I32,
  I64,
  F32,
  F64,
  PAGE,
  MAX_ARENA,
  MAX_STACK,
  MAX_DEPTH,
  INVALID,
  LINK,
  TRAP,
  EXHAUSTED,
};
