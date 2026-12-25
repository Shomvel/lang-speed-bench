"use strict";
function check(ok) {
  if (!ok) throw new RangeError("invalid DIMACS");
}

class Reader {
  constructor(data) {
    this.data = data;
    this.pos = 0;
  }
  eat(c) {
    if (this.data[this.pos] !== c) return false;
    this.pos++;
    return true;
  }
  skip() {
    while (this.pos < this.data.length) {
      if (this.eat(99)) {
        while (this.pos < this.data.length && !this.eat(10)) this.pos++;
      } else if (
        !this.eat(32) &&
        !this.eat(9) &&
        !this.eat(10) &&
        !this.eat(13)
      )
        break;
    }
  }
  number() {
    const start = this.pos;
    let n = 0;
    while (this.data[this.pos] >= 48 && this.data[this.pos] <= 57) {
      n = n * 10 + this.data[this.pos++] - 48;
      check(n <= 1000000);
    }
    check(
      this.pos > start &&
        (this.pos === this.data.length || this.data[this.pos] <= 32),
    );
    return n;
  }
}

class Solver {
  constructor(n) {
    this.arena = new Uint32Array(1024);
    this.end = 1;
    this.cursor = this.conflicts = this.originals = this.recent = 0;
    this.assigned = this.depth = 0;
    this.head = new Uint32Array(2 * n);
    this.value = new Uint32Array(n);
    this.level = new Uint32Array(n);
    this.reason = new Uint32Array(n);
    this.stamp = new Uint32Array(n);
    this.phase = new Uint32Array(n);
    this.heap = new Uint32Array(n);
    this.position = new Int32Array(n);
    this.score = new Uint32Array(n);
    this.trail = new Uint32Array(n);
    this.limits = new Uint32Array(n);
    this.learned = new Uint32Array(n);
    this.heapSize = n;
    this.contradiction = false;
    for (let v = 0; v < n; v++) this.heap[v] = this.position[v] = v;
  }
  higher(a, b) {
    return (
      this.score[a] > this.score[b] ||
      (this.score[a] === this.score[b] && a < b)
    );
  }
  put(i, v) {
    this.heap[i] = v;
    this.position[v] = i;
  }
  up(i, v) {
    while (i && this.higher(v, this.heap[(i - 1) >>> 1])) {
      this.put(i, this.heap[(i - 1) >>> 1]);
      i = (i - 1) >>> 1;
    }
    this.put(i, v);
  }
  down(i, v) {
    for (let j = i * 2 + 1; j < this.heapSize; j = i * 2 + 1) {
      if (j + 1 < this.heapSize && this.higher(this.heap[j + 1], this.heap[j]))
        j++;
      if (!this.higher(this.heap[j], v)) break;
      this.put(i, this.heap[j]);
      i = j;
    }
    this.put(i, v);
  }
  decide() {
    while (this.heapSize) {
      const v = this.heap[0],
        last = this.heap[--this.heapSize];
      this.position[v] = -1;
      if (this.heapSize) this.down(0, last);
      if (!this.value[v]) return 2 * v + this.phase[v];
    }
    return -1;
  }
  state(lit) {
    const x = this.value[lit >>> 1];
    return !x ? 0 : x === 1 + (lit & 1) ? 1 : 2;
  }
  assign(lit, cause) {
    const v = lit >>> 1;
    this.value[v] = 1 + (lit & 1);
    this.phase[v] = lit & 1;
    this.level[v] = this.depth;
    this.reason[v] = cause;
    this.trail[this.assigned++] = lit;
  }
  rewind(target) {
    if (this.depth <= target) return;
    while (this.assigned > this.limits[target]) {
      const v = this.trail[--this.assigned] >>> 1;
      this.value[v] = 0;
      if (this.position[v] === -1) this.up(this.heapSize++, v);
    }
    this.cursor = this.assigned;
    this.depth = target;
  }
  // Arena records: length, next links for the two watches, literals.
  attach(off) {
    for (let slot = 0; slot < 2; slot++) {
      const lit = this.arena[off + 3 + slot];
      this.arena[off + 1 + slot] = this.head[lit];
      this.head[lit] = off * 2 + slot;
    }
  }
  add(clause, n) {
    const off = this.end;
    this.end += 3 + n;
    if (this.end > this.arena.length) {
      const a = new Uint32Array(Math.max(this.end, this.arena.length * 2));
      a.set(this.arena);
      this.arena = a;
    }
    this.arena[off] = n;
    this.arena[off + 1] = this.arena[off + 2] = 0;
    this.arena.set(clause.subarray(0, n), off + 3);
    if (n >= 2) this.attach(off);
    return off;
  }
  propagate() {
    const a = this.arena;
    while (this.cursor < this.assigned) {
      const lit = this.trail[this.cursor++] ^ 1;
      let watch = this.head[lit],
        prev = 0;
      while (watch) {
        const off = watch >>> 1,
          slot = watch & 1,
          link = off + 1 + slot,
          next = a[link],
          base = off + 3;
        const other = a[base + 1 - slot],
          state = this.state(other);
        if (state !== 1) {
          const n = a[off];
          let k = 2;
          while (k < n && this.state(a[base + k]) === 2) k++;
          if (k < n) {
            const fresh = a[base + k];
            a[base + slot] = fresh;
            a[base + k] = lit;
            if (prev) a[prev] = next;
            else this.head[lit] = next;
            a[link] = this.head[fresh];
            this.head[fresh] = watch;
            watch = next;
            continue;
          }
          if (state === 2) return off;
          this.assign(other, off);
        }
        prev = link;
        watch = next;
      }
    }
    return 0;
  }

  analyze(off) {
    this.conflicts++;
    let length = 1,
      count = 0,
      idx = this.assigned,
      back = 0,
      pivot;
    do {
      for (let i = 0, n = this.arena[off]; i < n; i++) {
        const lit = this.arena[off + 3 + i],
          v = lit >>> 1;
        if (!this.level[v] || this.stamp[v] === this.conflicts) continue;
        this.stamp[v] = this.conflicts;
        this.score[v] += 65536;
        if (this.position[v] !== -1) this.up(this.position[v], v);
        if (this.level[v] === this.depth) count++;
        else {
          this.learned[length++] = lit;
          if (this.level[v] > back) {
            back = this.level[v];
            this.learned[length - 1] = this.learned[1];
            this.learned[1] = lit;
          }
        }
      }
      do {
        pivot = this.trail[--idx];
      } while (this.stamp[pivot >>> 1] !== this.conflicts);
      off = this.reason[pivot >>> 1];
    } while (--count);
    this.learned[0] = pivot ^ 1;
    this.rewind(back);
    this.assign(this.learned[0], this.add(this.learned, length));
    if (this.conflicts % 32 === 0) {
      for (let i = 0; i < this.score.length; i++) this.score[i] >>>= 1;
      for (let i = (this.heapSize >>> 1) - 1; i >= 0; i--)
        this.down(i, this.heap[i]);
    }
  }
  restart() {
    this.rewind(0);
    if (this.conflicts % 512 === 384) this.recent = this.end;
    if (this.conflicts % 512) return;
    let dst = this.originals;
    for (let src = this.originals; src < this.end; ) {
      const size = this.arena[src] + 3;
      if (size <= 6 || src >= this.recent) {
        this.arena.copyWithin(dst, src, src + size);
        dst += size;
      }
      src += size;
    }
    this.end = dst;
    this.head.fill(0);
    for (let p = 1; p < dst; p += this.arena[p] + 3)
      if (this.arena[p] >= 2) this.attach(p);
    this.cursor = 0;
  }
  solve() {
    if (this.contradiction) return false;
    for (;;) {
      const why = this.propagate();
      if (why) {
        if (!this.depth) return false;
        this.analyze(why);
        if (this.conflicts % 128 === 0) this.restart();
      } else {
        const lit = this.decide();
        if (lit === -1) return true;
        this.limits[this.depth++] = this.assigned;
        this.assign(lit, 0);
      }
    }
  }
}

module.exports = function solve(mode, data) {
  const r = new Reader(data);
  r.skip();
  check(mode === "solve");
  for (const c of "p cnf ") check(r.eat(c.charCodeAt(0)));
  const n = r.number();
  check(n > 0);
  r.skip();
  const count = r.number(),
    s = new Solver(n);
  const seen = new Uint32Array(n),
    clause = new Uint32Array(n);
  for (let i = 1; i <= count; i++) {
    let len = 0;
    for (;;) {
      r.skip();
      const neg = r.eat(45),
        x = r.number();
      check(x <= n && (!neg || x !== 0));
      if (x === 0) break;
      check(seen[x - 1] !== i);
      seen[x - 1] = i;
      clause[len++] = 2 * (x - 1) + Number(neg);
    }
    if (!len) s.contradiction = true;
    else if (len === 1) {
      const state = s.state(clause[0]);
      if (state === 2) s.contradiction = true;
      else if (!state) s.assign(clause[0], 0);
    } else s.add(clause, len);
  }
  r.skip();
  check(r.pos === data.length);
  s.originals = s.end;
  if (!s.solve()) return Buffer.from("UNSAT\n");
  const out = Buffer.alloc(n + 5);
  out.write("SAT\n");
  for (let i = 0; i < n; i++) out[i + 4] = s.value[i] === 1 ? 49 : 48;
  out[n + 4] = 10;
  return out;
};
