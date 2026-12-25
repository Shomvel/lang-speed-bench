"use strict";
const { check } = require("./catalog.cjs");
const MAX = (1n << 63n) - 1n;

class Plan {
  constructor(db, q) {
    this.db = db;
    this.q = q;
    this.scans = new Array(db.sizes.length);
    this.base = this.addTable(q.base);
    this.joins = q.joins.map((link) => this.bindJoin(link));
    for (const f of q.filters) this.bindFilter(f);
    for (const f of q.fields) this.bindField(f);
    const grouped = new Set(q.keys);
    check(grouped.size === q.keys.length);
    q.fields.forEach((f, i) => check(grouped.has(i) === (f.agg === "key")));
  }
  addTable(name) {
    const t = this.db.tables.get(name);
    check(t !== undefined && !this.scans[t]);
    const scan = {
      table: t,
      first: 0,
      after: this.db.sizes[t],
      index: null,
      filters: [],
    };
    this.scans[t] = scan;
    return scan;
  }
  bindJoin(link) {
    const scan = this.addTable(link.name),
      build = [],
      probe = [];
    for (const [left, right] of link.keys) {
      let a = this.db.columns.get(left),
        b = this.db.columns.get(right);
      check(a && b);
      if (b.table === scan.table) [a, b] = [b, a];
      check(
        a.table === scan.table &&
          b.table !== scan.table &&
          this.scans[b.table] &&
          (a.kind === 1) === (b.kind === 1),
      );
      build.push(a);
      probe.push(b);
    }
    return { scan, build, probe, slots: null };
  }
  bindFilter({ name, op, literal, value }) {
    const col = this.db.columns.get(name);
    check(
      col && this.scans[col.table] && (col.kind === 1) === (literal !== null),
    );
    const s = this.scans[col.table];
    let part = null;
    if (col.kind === 1) {
      if (op === "like") {
        check(
          literal.length >= 2 &&
            literal.startsWith("%") &&
            literal.endsWith("%"),
        );
        part = literal.slice(1, -1);
        check(!part.includes("%") && !part.includes("_"));
      } else {
        check(op === "=");
        value = this.db.dict.indexOf(literal);
      }
    } else check(op !== "like");
    if (col.kind !== 2 || (s.index && s.index !== col)) {
      s.filters.push({ col, op, value, part });
      return;
    }
    s.index = col;
    if (op === "=" || op === ">" || op === ">=")
      s.first = Math.max(s.first, col.seek(value + (op === ">" ? 1 : 0)));
    if (op === "=" || op === "<" || op === "<=")
      s.after = Math.min(s.after, col.seek(value + (op === "<" ? 0 : 1)));
  }
  // Check absolute magnitudes before writing to signed 64-bit vector slots.
  bindField(f) {
    if (f.agg === "count") return;
    const bounds = [];
    for (const op of f.code) {
      if (op.op === "literal") bounds.push(op.value);
      else if (op.op === "column") {
        const c = this.db.columns.get(op.name);
        check(c && this.scans[c.table]);
        if (c.kind === 1) {
          check(f.agg === "key" && f.code.length === 1);
          f.text = true;
        }
        op.col = c;
        bounds.push(BigInt(c.high));
      } else {
        check(bounds.length >= 2);
        const b = bounds.pop(),
          a = bounds.pop();
        const v = op.op === "*" ? a * b : op.op === "/" ? a : a + b;
        check(v <= MAX);
        bounds.push(v);
      }
      check(bounds.length <= 16);
    }
    check(
      bounds.length === 1 &&
        (f.agg === "key" ||
          bounds[0] * BigInt(this.db.sizes[this.base.table]) <= MAX),
    );
  }
}
module.exports = Plan;
