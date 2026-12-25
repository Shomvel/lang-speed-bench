"use strict";
const WIDTH = 32;
const INITIAL = 0xcbf29ce484222325n;
function fold(h, v) {
  return BigInt.asUintN(64, (h ^ v) * 0x100000001b3n);
}
function check(ok) {
  if (!ok) throw new RangeError("invalid trace");
}

// Page links are numeric slot offsets; keys and values retain all 64 bits.
// Only a checked, arena-local child offset is ever converted back to Number.
class Tree {
  constructor(limit, wide) {
    const pages = Math.floor(limit / 15) + 18;
    this.high = wide ? new BigUint64Array(pages * WIDTH) : null;
    this.low = new BigUint64Array(pages * WIDTH);
    this.values = new BigUint64Array(pages * WIDTH);
    this.count = new Uint32Array(pages);
    this.next = new Uint32Array(pages);
    this.path = new Uint32Array(8);
    this.slots = new Uint32Array(8);
  }
  reset() {
    this.free = this.height = 0;
    this.cursor = WIDTH;
    this.root = this.alloc();
  }
  alloc() {
    let p = this.free;
    if (p) this.free = this.next[p >>> 5];
    else {
      p = this.cursor;
      this.cursor += WIDTH;
      check(p < this.low.length);
    }
    this.count[p >>> 5] = this.next[p >>> 5] = 0;
    return p;
  }
  recycle(p) {
    this.next[p >>> 5] = this.free;
    this.free = p;
  }
  copy(dest, src, n) {
    if (!n) return;
    if (this.high) this.high.copyWithin(dest, src, src + n);
    this.low.copyWithin(dest, src, src + n);
    this.values.copyWithin(dest, src, src + n);
  }
  key(dest, src) {
    if (this.high) this.high[dest] = this.high[src];
    this.low[dest] = this.low[src];
  }
  compare(i, hi, lo) {
    if (this.high) {
      const q = this.high[i];
      if (q !== hi) return q < hi ? -1 : 1;
    }
    const q = this.low[i];
    return q === lo ? 0 : q < lo ? -1 : 1;
  }
  find(p, hi, lo, branch) {
    let left = p,
      right = p + this.count[p >>> 5];
    while (left < right) {
      const m = (left + right) >>> 1;
      if (this.compare(m, hi, lo) < (branch ? 1 : 0)) left = m + 1;
      else right = m;
    }
    return branch && left > p ? left - 1 : left;
  }
  insert(p, i, hi, lo, value) {
    this.copy(i + 1, i, p + this.count[p >>> 5] - i);
    if (this.high) this.high[i] = hi;
    this.low[i] = lo;
    this.values[i] = value;
    this.count[p >>> 5]++;
  }
  remove(p, i) {
    this.copy(i, i + 1, p + this.count[p >>> 5] - i - 1);
    this.count[p >>> 5]--;
  }
  split(p) {
    const r = this.alloc();
    this.copy(r, p + 16, 16);
    this.count[p >>> 5] = this.count[r >>> 5] = 16;
    this.next[r >>> 5] = this.next[p >>> 5];
    this.next[p >>> 5] = r;
    return r;
  }
  leaf(hi, lo) {
    let p = this.root;
    for (let d = 0; d < this.height; d++)
      p = Number(this.values[this.find(p, hi, lo, true)]);
    return p;
  }
  get(hi, lo) {
    const p = this.leaf(hi, lo),
      i = this.find(p, hi, lo, false);
    return i < p + this.count[p >>> 5] && this.compare(i, hi, lo) === 0
      ? this.values[i]
      : 0n;
  }
  put(hi, lo, v) {
    if (this.count[this.root >>> 5] === WIDTH) {
      const old = this.root;
      this.root = this.alloc();
      this.key(this.root, old);
      this.values[this.root] = BigInt(old);
      this.count[this.root >>> 5] = 1;
      this.height++;
    }
    let p = this.root;
    for (let d = 0; d < this.height; d++) {
      const i = this.find(p, hi, lo, true);
      let child = Number(this.values[i]);
      if (this.count[child >>> 5] === WIDTH) {
        const right = this.split(child);
        this.insert(
          p,
          i + 1,
          this.high ? this.high[right] : 0n,
          this.low[right],
          BigInt(right),
        );
        if (this.compare(right, hi, lo) <= 0) child = right;
      }
      if (i === p && this.compare(p, hi, lo) > 0) {
        if (this.high) this.high[p] = hi;
        this.low[p] = lo;
      }
      p = child;
    }
    const i = this.find(p, hi, lo, false);
    if (i < p + this.count[p >>> 5] && this.compare(i, hi, lo) === 0) {
      const old = this.values[i];
      this.values[i] = v;
      return old;
    }
    this.insert(p, i, hi, lo, v);
    return 0n;
  }
  rebalance(parent, i) {
    const j = Math.max(parent, i - 1);
    const l = Number(this.values[j]),
      r = Number(this.values[j + 1]);
    const ln = this.count[l >>> 5],
      rn = this.count[r >>> 5];
    if (ln + rn >= WIDTH) {
      if (i === parent) {
        this.copy(l + ln, r, 1);
        this.count[l >>> 5]++;
        this.remove(r, r);
      } else {
        const last = l + ln - 1;
        this.insert(
          r,
          r,
          this.high ? this.high[last] : 0n,
          this.low[last],
          this.values[last],
        );
        this.count[l >>> 5]--;
      }
      this.key(j + 1, r);
    } else {
      this.copy(l + ln, r, rn);
      this.count[l >>> 5] += rn;
      this.next[l >>> 5] = this.next[r >>> 5];
      this.recycle(r);
      this.remove(parent, j + 1);
    }
    this.key(j, l);
  }

  erase(hi, lo) {
    let p = this.root;
    for (let d = 0; d < this.height; d++) {
      this.path[d] = p;
      const i = this.find(p, hi, lo, true);
      this.slots[d] = i;
      p = Number(this.values[i]);
    }
    const i = this.find(p, hi, lo, false);
    if (i === p + this.count[p >>> 5] || this.compare(i, hi, lo) !== 0)
      return 0n;
    const old = this.values[i];
    this.remove(p, i);
    for (let d = this.height - 1; d >= 0; d--) {
      const parent = this.path[d],
        slot = this.slots[d];
      if (this.count[p >>> 5] < 16) this.rebalance(parent, slot);
      else {
        if (
          this.compare(slot, this.high ? this.high[p] : 0n, this.low[p]) === 0
        )
          break;
        this.key(slot, p);
        if (slot !== parent) break;
      }
      p = parent;
    }
    if (this.height && this.count[this.root >>> 5] === 1) {
      const oldRoot = this.root;
      this.root = Number(this.values[oldRoot]);
      this.recycle(oldRoot);
      this.height--;
    }
    return old;
  }
  scan(hi, lo, n) {
    let p = this.leaf(hi, lo),
      i = this.find(p, hi, lo, false),
      h = INITIAL;
    while (p && n) {
      const end = Math.min(p + this.count[p >>> 5], i + n);
      n -= end - i;
      while (i < end) h = fold(h, this.values[i++]);
      p = this.next[p >>> 5];
      i = p;
    }
    return h;
  }
  suffix(r) {
    const v = BigInt(r),
      s = v * 0x9e3779b1n;
    return this.high
      ? ((v & 255n) << 56n) | (s & 0x00ffffffffffffffn)
      : (v << 32n) | (s & 0xffffffffn);
  }
}

module.exports = function replay(mode, data) {
  check(mode === "u64" || mode === "key16");
  check(data.length >= 24 && data.readUInt32LE(0) === 0x32335442);
  const n = data.readUInt32LE(4),
    c = data.readUInt32LE(8),
    a = data.readUInt32LE(12),
    e = data.readUInt32LE(16),
    m = data.readUInt32LE(20);
  check(
    n > 0 &&
      n <= 10000000 &&
      e <= 1000000 &&
      data.length === 4 * (6 + n + c + a + e + m),
  );
  const limit = n + e,
    t = new Tree(limit, mode === "key16"),
    out = Buffer.alloc(56);
  for (let pass = 0; pass < 2; pass++) {
    t.reset();
    for (let i = 0; i < n; i++) {
      const r = pass ? data.readUInt32LE(24 + 4 * i) : i;
      const hi = t.high ? BigInt(r >>> 8) : 0n;
      check(r < n && t.put(hi, t.suffix(r), BigInt(r + 1)) === 0n);
    }
    out.writeBigUInt64LE(t.scan(0n, 0n, limit), pass * 8);
  }
  let index = n,
    offset = 16;
  for (const count of [c, a, e, m]) {
    let h = INITIAL;
    for (let i = 0; i < count; i++, index++) {
      const op = data.readUInt32LE(24 + 4 * index),
        r = op & 0x0fffffff;
      check(r < limit);
      const hi = t.high ? BigInt(r >>> 8) : 0n,
        lo = t.suffix(r);
      let v;
      switch (op >>> 28) {
        case 0:
          v = t.get(hi, lo);
          break;
        case 1:
          v = t.put(hi, lo, (BigInt(index + 1) << 32n) | BigInt(r + 1));
          break;
        case 2:
          v = t.scan(hi, lo, 100);
          break;
        case 3:
          v = t.erase(hi, lo);
          break;
        default:
          throw new RangeError("invalid opcode");
      }
      h = fold(h, v);
    }
    out.writeBigUInt64LE(h, offset);
    offset += 8;
  }
  out.writeBigUInt64LE(t.scan(0n, 0n, limit), 48);
  return out;
};
