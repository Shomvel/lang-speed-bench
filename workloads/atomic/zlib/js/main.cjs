"use strict";
const lengths = [
  3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67,
  83, 99, 115, 131, 163, 195, 227, 258,
];
const distances = [
  1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769,
  1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577,
];
const order = [
  16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15,
];

function check(ok) {
  if (!ok) throw new RangeError("invalid gzip");
}

function build(lens, codes = false) {
  const count = new Int32Array(16),
    next = new Int32Array(16),
    rev = new Int32Array(lens.length);
  for (const n of lens) if (n) count[n]++;
  let space = 1;
  for (let k = 1; k <= 15; k++) {
    next[k] = 2 * (next[k - 1] + count[k - 1]);
    space = space * 2 - count[k];
    check(space >= 0);
  }
  check(
    !space ||
      (!codes && (space === 32768 || (space === 16384 && count[1] === 1))),
  );
  let table = new Uint32Array(512);
  for (let s = 0; s < lens.length; s++) {
    const n = lens[s];
    if (!n) continue;
    let c = next[n]++,
      r = 0;
    for (let i = 0; i < n; i++) {
      r = r * 2 + (c & 1);
      c >>>= 1;
    }
    rev[s] = r;
    if (n > 9) table[r & 511] = Math.max(table[r & 511], n - 9);
  }
  let end = 512;
  for (let i = 0; i < 512; i++) {
    const w = table[i];
    if (w) {
      table[i] = (end << 8) | 16 | w;
      end += 1 << w;
    }
  }
  if (end > 512) {
    const enlarged = new Uint32Array(end);
    enlarged.set(table);
    table = enlarged;
  }
  for (let s = 0; s < lens.length; s++) {
    let n = lens[s];
    if (!n) continue;
    let idx = rev[s],
      base = 0,
      size = 512;
    if (n > 9) {
      const branch = table[idx & 511];
      base = branch >>> 8;
      size = 1 << (branch & 15);
      n -= 9;
      idx >>>= 9;
    }
    for (; idx < size; idx += 1 << n) table[base + idx] = (s << 8) | n;
  }
  return table;
}

class Bits {
  constructor(data) {
    this.data = data;
    this.end = data.length - 8;
    this.pos = 10;
    this.word = 0;
    this.have = 0;
  }
  // The largest request is 16 bits, so even with lookahead only 23 bits are live.
  peek(n) {
    while (this.have < n && this.pos < this.end) {
      this.word |= this.data[this.pos++] << this.have;
      this.have += 8;
    }
    return this.word & ((1 << n) - 1);
  }
  take(n) {
    const v = this.peek(n);
    check(n <= this.have);
    this.word >>>= n;
    this.have -= n;
    return v;
  }
  decode(table) {
    let v = table[this.peek(9)];
    if (v & 16) {
      this.take(9);
      v = table[(v >>> 8) + this.peek(v & 15)];
    }
    check(v !== 0);
    this.take(v & 15);
    return v >>> 8;
  }
  inflateBlock(kind, out, pos) {
    let nl = 288,
      nd = 32;
    const lens = new Uint8Array(320);
    if (kind === 1) {
      for (let i = 0; i < 288; i++)
        lens[i] = i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8;
      lens.fill(5, 288);
    } else {
      nl = this.take(5) + 257;
      nd = this.take(5) + 1;
      check(nl <= 286 && nd <= 30);
      const nc = this.take(4) + 4,
        cl = new Uint8Array(19);
      for (let i = 0; i < nc; i++) cl[order[i]] = this.take(3);
      const code = build(cl, true);
      for (let i = 0; i < nl + nd; ) {
        let v = this.decode(code),
          repeat = 1;
        if (v === 16) {
          check(i > 0);
          repeat = this.take(2) + 3;
          v = lens[i - 1];
        } else if (v === 17) {
          repeat = this.take(3) + 3;
          v = 0;
        } else if (v === 18) {
          repeat = this.take(7) + 11;
          v = 0;
        }
        check(i + repeat <= nl + nd);
        lens.fill(v, i, i + repeat);
        i += repeat;
      }
    }
    check(lens[256] !== 0);
    const lit = build(lens.subarray(0, nl)),
      dist = build(lens.subarray(nl, nl + nd));

    for (;;) {
      const s = this.decode(lit);
      if (s < 256) {
        check(pos < out.length);
        out[pos++] = s;
        continue;
      }
      if (s === 256) return pos;
      check(s <= 285);
      const k = s - 257;
      const n = lengths[k] + this.take(k < 8 || k === 28 ? 0 : (k >>> 2) - 1);
      const d = this.decode(dist);
      check(d < 30);
      const back = distances[d] + this.take(d < 4 ? 0 : (d >>> 1) - 1);
      const stop = pos + n;
      check(back <= pos && stop <= out.length);
      for (; pos < stop; pos++) out[pos] = out[pos - back];
    }
  }
}

function crc32(bytes) {
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let x = i;
    for (let j = 0; j < 8; j++) x = (x >>> 1) ^ (x & 1 ? 0xedb88320 : 0);
    table[i] = x;
  }
  let crc = -1;
  for (let i = 0; i < bytes.length; i++)
    crc = table[(crc ^ bytes[i]) & 255] ^ (crc >>> 8);
  return ~crc >>> 0;
}

module.exports = function inflate(mode, data) {
  check(
    mode === "inflate" &&
      data.length >= 18 &&
      data.readUInt32LE(0) === 0x00088b1f,
  );
  const n = data.readUInt32LE(data.length - 4);
  check(n <= 64 << 20);
  const out = Buffer.alloc(n),
    b = new Bits(data);
  let pos = 0,
    last;
  do {
    last = b.take(1);
    const kind = b.take(2);
    check(kind !== 3);
    if (kind === 0) {
      b.take(b.have % 8);
      const count = b.take(16);
      check(
        (count ^ b.take(16)) === 65535 &&
          !b.have &&
          count <= n - pos &&
          count <= b.end - b.pos,
      );
      out.set(data.subarray(b.pos, b.pos + count), pos);
      b.pos += count;
      pos += count;
    } else pos = b.inflateBlock(kind, out, pos);
  } while (!last);
  check(
    b.pos === b.end &&
      b.have < 8 &&
      n === pos &&
      crc32(out) === data.readUInt32LE(b.end),
  );
  return out;
};
