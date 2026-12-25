"use strict";
const { check } = require("./catalog.cjs");
const WIDTH = 1024;

function matches(f, x, dict) {
  switch (f.op) {
    case "=":
      return x === f.value;
    case "<":
      return x < f.value;
    case "<=":
      return x <= f.value;
    case ">":
      return x > f.value;
    case ">=":
      return x >= f.value;
    case "like":
      return dict[x].includes(f.part);
  }
}
function bucket(h, mask) {
  const z = Math.imul(h, 2654435761);
  return (z ^ (z >>> 16)) & mask;
}
function locate({ build, slots }, a, b) {
  const mask = slots.length - 1;
  const hash = build.length === 1 ? a : Math.imul(a, 65599) ^ b;
  let pos = bucket(hash, mask);
  while (slots[pos]) {
    const row = slots[pos] - 1;
    if (
      build[0].cells[row] === a &&
      (build.length === 1 || build[1].cells[row] === b)
    )
      break;
    pos = (pos + 1) & mask;
  }
  return pos;
}

class Batch {
  constructor() {
    this.n = 0;
    this.active = new Uint32Array(WIDTH);
    this.rows = Array.from({ length: 8 }, () => new Uint32Array(WIDTH));
    this.stack = Array.from({ length: 16 }, () => new BigInt64Array(WIDTH));
    this.results = Array.from({ length: 16 }, () => new BigInt64Array(WIDTH));
  }
  scan(db, s, start) {
    const ids = this.rows[s.table],
      active = this.active;
    this.n = Math.min(WIDTH, s.after - start);
    for (let i = 0; i < this.n; i++) {
      active[i] = i;
      ids[i] = s.index ? s.index.rows[start + i] : start + i;
    }
    for (const f of s.filters) {
      let keep = 0;
      for (let i = 0; i < this.n; i++) {
        const lane = active[i];
        if (matches(f, f.col.cells[ids[lane]], db.dict)) active[keep++] = lane;
      }
      this.n = keep;
    }
  }
  buildTable(db, j) {
    const { scan, build } = j;
    let size = 2;
    while (size < db.sizes[scan.table] * 2) size *= 2;
    j.slots = new Uint32Array(size);
    for (let start = scan.first; start < scan.after; start += WIDTH) {
      this.scan(db, scan, start);
      for (let i = 0; i < this.n; i++) {
        const row = this.rows[scan.table][this.active[i]];
        const pos = locate(
          j,
          build[0].cells[row],
          build.length === 1 ? 0 : build[1].cells[row],
        );
        check(!j.slots[pos]);
        j.slots[pos] = row + 1;
      }
    }
  }
  probe(j) {
    const [left, right] = j.probe;
    let keep = 0;
    for (let i = 0; i < this.n; i++) {
      const lane = this.active[i];
      const a = left.cells[this.rows[left.table][lane]];
      const b = right ? right.cells[this.rows[right.table][lane]] : 0;
      const found = j.slots[locate(j, a, b)];
      if (found) {
        this.rows[j.scan.table][lane] = found - 1;
        this.active[keep++] = lane;
      }
    }
    this.n = keep;
  }
  evaluate(k, f) {
    const { stack, n, rows, active } = this;
    let top = 0;
    for (const op of f.code) {
      if (op.op === "column") {
        const out = stack[top++],
          col = op.col,
          ids = rows[col.table];
        for (let i = 0; i < n; i++) out[i] = BigInt(col.cells[ids[active[i]]]);
      } else if (op.op === "literal") stack[top++].fill(op.value, 0, n);
      else {
        const y = stack[--top],
          x = stack[top - 1];
        switch (op.op) {
          case "+":
            for (let i = 0; i < n; i++) x[i] += y[i];
            break;
          case "-":
            for (let i = 0; i < n; i++) x[i] -= y[i];
            break;
          case "*":
            for (let i = 0; i < n; i++) x[i] *= y[i];
            break;
          case "/":
            for (let i = 0; i < n; i++) x[i] /= y[i];
            break;
        }
      }
    }
    if (f.agg !== "count") this.results[k].set(stack[0].subarray(0, n));
  }
}
module.exports = { WIDTH, bucket, Batch };
