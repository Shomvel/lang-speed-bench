"use strict";
function check(ok) {
  if (!ok) throw new RangeError("invalid scene");
}
function grow(a) {
  const b = new Int32Array(a.length * 2);
  b.set(a);
  return b;
}

function lerp(a, b, t) {
  return Math.fround(a + Math.fround((b - a) * t));
}
function cubic(a, b, c, d, t) {
  const ab = lerp(a, b, t),
    bc = lerp(b, c, t),
    cd = lerp(c, d, t);
  return Math.trunc(lerp(lerp(ab, bc, t), lerp(bc, cd, t), t) + 0.5);
}
function over(src, dst, a) {
  return Math.floor((src * a + dst * (255 - a) + 127) / 255);
}

class Canvas {
  constructor(w, h, data) {
    this.w = w;
    this.h = h;
    this.data = data;
    this.pos = 12;
    this.heads = new Int32Array(4 * h);
    this.edges = new Int32Array(7 * 64);
    this.active = new Int32Array(64);
    this.events = new Int32Array(2 * 64);
    this.coverage = new Uint8Array(16 * w);
    this.frame = Buffer.alloc(w * h * 4);
  }
  point() {
    const p = this.data.readUInt32LE(this.pos);
    this.pos += 4;
    check((p & 65535) <= 16 * this.w && p >>> 16 <= 16 * this.h);
    return p;
  }
  add(a, b) {
    let winding = 1;
    if (a >>> 16 > b >>> 16) {
      winding = -1;
      [a, b] = [b, a];
    }
    const x = a & 65535,
      y = a >>> 16,
      begin = (y + 1) >>> 2,
      end = ((b >>> 16) + 1) >>> 2;
    if (begin === end) return;
    this.first = Math.min(this.first, begin);
    this.last = Math.max(this.last, end);
    const i = this.count * 7;
    if (i === this.edges.length) this.edges = grow(this.edges);
    const e = this.edges;
    e[i] = x;
    e[i + 1] = y;
    e[i + 2] = (b & 65535) - x;
    e[i + 3] = (b >>> 16) - y;
    e[i + 4] = end;
    e[i + 5] = winding;
    e[i + 6] = this.heads[begin];
    this.heads[begin] = ++this.count;
  }
  path(count) {
    this.count = this.last = 0;
    this.first = 4 * this.h;
    const start = this.point();
    let p = start;
    for (let i = 0; i < count; i++) {
      const tag = this.data[this.pos++];
      if (tag === 1) {
        const q = this.point();
        this.add(p, q);
        p = q;
      } else {
        check(tag === 3);
        const a = p,
          b = this.point(),
          c = this.point(),
          d = this.point();
        for (let k = 1; k <= 8; k++) {
          const t = k * 0.125;
          const x = cubic(a & 65535, b & 65535, c & 65535, d & 65535, t);
          const y = cubic(a >>> 16, b >>> 16, c >>> 16, d >>> 16, t);
          const q = x | (y << 16);
          this.add(p, q);
          p = q;
        }
      }
    }
    check(p === start);
  }

  crossings(y) {
    const edge = this.edges;
    for (let id = this.heads[y]; id; id = edge[(id - 1) * 7 + 6]) {
      if (this.live === this.active.length) {
        this.active = grow(this.active);
        this.events = grow(this.events);
      }
      this.active[this.live++] = id - 1;
    }
    this.heads[y] = 0;
    let keep = 0;
    const events = this.events;
    for (let i = 0; i < this.live; i++) {
      const e = this.active[i] * 7;
      if (y >= edge[e + 4]) continue;
      const dy = edge[e + 3];
      const x = Math.floor(
        ((edge[e] + 2) * dy + (4 * y + 2 - edge[e + 1]) * edge[e + 2]) /
          (4 * dy),
      );
      let j = keep * 2;
      this.active[keep++] = this.active[i];
      while (j > 0 && events[j - 2] > x) {
        events[j] = events[j - 2];
        events[j + 1] = events[j - 1];
        j -= 2;
      }
      events[j] = x;
      events[j + 1] = edge[e + 5];
    }
    this.live = keep;
  }
  span(y, begin, end) {
    this.left = Math.min(this.left, begin >>> 6);
    this.right = Math.max(this.right, (end + 63) >>> 6);
    while (begin < end) {
      const x = begin >>> 2,
        stop = Math.min(end, 4 * x + 4);
      this.coverage[(x >>> 4) * 256 + (y % 16) * 16 + (x % 16)] += stop - begin;
      begin = stop;
    }
  }
  blend(band, color) {
    const r = color & 255,
      g = (color >>> 8) & 255,
      b = (color >>> 16) & 255,
      opacity = color >>> 24;
    const frame = this.frame,
      hits = this.coverage;
    for (let tile = this.left; tile < this.right; tile++) {
      for (let y = 0; y < 16; y++) {
        const base = tile * 256 + y * 16,
          row = ((band * 16 + y) * this.w + tile * 16) * 4;
        for (let x = 0; x < 16; x++) {
          const n = hits[base + x];
          if (!n) continue;
          hits[base + x] = 0;
          const a = (opacity * n + 8) >>> 4,
            i = row + 4 * x;
          frame[i] = over(r, frame[i], a);
          frame[i + 1] = over(g, frame[i + 1], a);
          frame[i + 2] = over(b, frame[i + 2], a);
          frame[i + 3] = over(255, frame[i + 3], a);
        }
      }
    }
  }
  rasterize(color) {
    this.left = this.w / 16;
    this.live = this.right = 0;
    for (let y = this.first; y < this.last; y++) {
      this.crossings(y);
      let prev = 0,
        winding = 0;
      for (let i = 0; i < this.live * 2; i += 2) {
        const x = this.events[i];
        if (winding !== 0 && prev < x) this.span(y >>> 2, prev, x);
        winding += this.events[i + 1];
        prev = x;
      }
      if (y % 64 === 63 || y + 1 === this.last) {
        this.blend(y >>> 6, color);
        this.left = this.w / 16;
        this.right = 0;
      }
    }
  }
}

module.exports = function rasterize(mode, data) {
  check(
    mode === "fill" && data.length >= 12 && data.readUInt32LE(0) === 0x31443252,
  );
  const w = data.readUInt16LE(4),
    h = data.readUInt16LE(6),
    paths = data.readUInt32LE(8);
  check(
    w > 0 &&
      h > 0 &&
      w <= 1024 &&
      h <= 1024 &&
      w % 16 === 0 &&
      h % 16 === 0 &&
      paths <= 65535,
  );
  const c = new Canvas(w, h, data);
  for (let i = 0; i < paths; i++) {
    const color = data.readUInt32LE(c.pos),
      count = data.readUInt32LE(c.pos + 4);
    c.pos += 8;
    check(count <= 65535);
    c.path(count);
    c.rasterize(color);
  }
  check(c.pos === data.length);
  return c.frame;
};
