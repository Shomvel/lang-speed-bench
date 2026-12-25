"use strict";
const { check, Reader, Catalog } = require("./catalog.cjs");
const Query = require("./syntax.cjs");
const Plan = require("./plan.cjs");
const { WIDTH, bucket, Batch } = require("./vectors.cjs");

class Group {
  constructor(hash) {
    this.hash = hash;
    this.count = 0;
    this.values = new BigInt64Array(16);
  }
}
class Groups {
  constructor({ q, db }) {
    this.q = q;
    this.db = db;
    this.slots = new Uint32Array(16);
    this.rows = [];
    if (!q.keys.length) {
      this.rows.push(new Group(0));
      this.slots[0] = 1;
    }
  }
  grow() {
    const slots = (this.slots = new Uint32Array(this.slots.length * 2));
    const mask = slots.length - 1;
    for (let i = 0; i < this.rows.length; i++) {
      let pos = bucket(this.rows[i].hash, mask);
      while (slots[pos]) pos = (pos + 1) & mask;
      slots[pos] = i + 1;
    }
  }
  lookup(results, i) {
    if (this.rows.length * 2 >= this.slots.length) this.grow();
    const {
      slots,
      rows,
      q: { keys },
    } = this;
    let h = 0;
    // Hash the low word only, compare the entire signed 64-bit key.
    for (const k of keys)
      h = Math.imul(h, 65599) ^ Number(BigInt.asUintN(32, results[k][i]));
    const mask = slots.length - 1;
    let pos = bucket(h, mask);
    while (slots[pos]) {
      const g = rows[slots[pos] - 1];
      let equal = true;
      for (const k of keys)
        if (g.values[k] !== results[k][i]) {
          equal = false;
          break;
        }
      if (equal) return g;
      pos = (pos + 1) & mask;
    }
    const g = new Group(h);
    for (const k of keys) g.values[k] = results[k][i];
    rows.push(g);
    slots[pos] = rows.length;
    return g;
  }
  aggregate({ n, results }) {
    const { fields } = this.q;
    for (let i = 0; i < n; i++) {
      const g = this.lookup(results, i);
      g.count++;
      for (let k = 0; k < fields.length; k++) {
        const agg = fields[k].agg;
        if (agg === "count") g.values[k] = BigInt(g.count);
        else if (agg !== "key") g.values[k] += results[k][i];
      }
    }
  }
  before(a, b) {
    for (const { k, desc } of this.q.order) {
      const x = this.rows[a].values[k],
        y = this.rows[b].values[k];
      if (x !== y) return desc ? x > y : x < y;
    }
    return a < b;
  }
  sift(heap, n) {
    let i = 0;
    while (i * 2 + 1 < n) {
      let k = i * 2 + 1;
      if (k + 1 < n && this.before(heap[k], heap[k + 1])) k++;
      if (!this.before(heap[i], heap[k])) break;
      [heap[i], heap[k]] = [heap[k], heap[i]];
      i = k;
    }
  }
  top() {
    const limit = this.q.limit,
      heap = [];
    if (!limit) return heap;
    for (let i = 0; i < this.rows.length; i++) {
      if (heap.length < limit) {
        let j = heap.length;
        while (j > 0 && this.before(heap[(j - 1) >>> 1], i)) {
          heap[j] = heap[(j - 1) >>> 1];
          j = (j - 1) >>> 1;
        }
        heap[j] = i;
      } else if (this.before(i, heap[0])) {
        heap[0] = i;
        this.sift(heap, heap.length);
      }
    }
    for (let n = heap.length - 1; n > 0; n--) {
      [heap[0], heap[n]] = [heap[n], heap[0]];
      this.sift(heap, n);
    }
    return heap;
  }
  render(out) {
    for (const id of this.top()) {
      const g = this.rows[id];
      for (let k = 0; k < this.q.fields.length; k++) {
        if (k) out.push("|");
        const f = this.q.fields[k],
          x = g.values[k];
        if (!g.count && f.agg !== "count") out.push("NULL");
        else if (f.text) out.push(this.db.dict[Number(x)]);
        else if (f.agg === "avg") {
          const scaled = (Number(x) / g.count) * 10000 + 0.5;
          check(x >= 0n && scaled < 2 ** 63);
          const v = BigInt(Math.floor(scaled));
          out.push(
            String(v / 10000n),
            ".",
            String(v % 10000n).padStart(4, "0"),
          );
        } else out.push(String(x));
      }
      out.push("\n");
    }
    out.push("\n");
  }
}

function execute(plan, b, out) {
  const { db, base, joins, q } = plan;
  for (const j of joins) b.buildTable(db, j);
  const groups = new Groups(plan);
  for (let start = base.first; start < base.after; start += WIDTH) {
    b.scan(db, base, start);
    for (const j of joins) b.probe(j);
    if (!b.n) continue;
    for (let k = 0; k < q.fields.length; k++) b.evaluate(k, q.fields[k]);
    groups.aggregate(b);
  }
  groups.render(out);
}

module.exports = function run(mode, data) {
  check(mode === "query");
  const r = new Reader(data),
    db = new Catalog(r);
  const count = r.number();
  check(count > 0 && count <= 64);
  const b = new Batch(),
    out = [];
  for (let i = 0; i < count; i++) {
    const q = new Query(r.text());
    execute(new Plan(db, q), b, out);
  }
  check(r.pos === data.length);
  return Buffer.from(out.join(""), "ascii");
};
