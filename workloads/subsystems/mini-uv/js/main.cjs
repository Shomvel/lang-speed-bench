"use strict";
const Index = require("./index.cjs");
const { Solver, highest } = require("./solver.cjs");

// Package IDs compare in bytewise name order.
class Ready {
  items = [];
  push(p) {
    const a = this.items;
    let i = a.length;
    while (i > 0) {
      const parent = (i - 1) >>> 1;
      if (p >= a[parent]) break;
      a[i] = a[parent];
      i = parent;
    }
    a[i] = p;
  }
  pop() {
    const a = this.items,
      first = a[0],
      last = a.pop();
    if (a.length) {
      let i = 0;
      while (2 * i + 1 < a.length) {
        let child = 2 * i + 1;
        if (child + 1 < a.length && a[child + 1] < a[child]) child++;
        if (a[child] >= last) break;
        a[i] = a[child];
        i = child;
      }
      a[i] = last;
    }
    return first;
  }
}

function writePlan({ db, domains }, roots, out) {
  const { n, edges, packages, releases } = db;
  const selected = new Array(n),
    dependents = new Array(n),
    waiting = new Int32Array(n);
  const visit = [],
    ready = new Ready();
  let count = 0;
  function requireEdge({ pkg, allowed }) {
    if (!(domains[pkg] & allowed))
      throw new RangeError("unsatisfied dependency");
    visit.push(pkg);
  }
  for (let i = roots.start; i < roots.end; i++) requireEdge(edges[i]);
  while (visit.length) {
    const p = visit.pop();
    if (selected[p]) continue;
    const m = domains[p];
    if (!m || m & 1n || m & (m - 1n))
      throw new RangeError("unresolved package");
    selected[p] = releases[packages[p].start + highest(m)];
    count++;
    const { start, end } = selected[p].deps;
    for (let i = start; i < end; i++) {
      const e = edges[i];
      requireEdge(e);
      (dependents[e.pkg] ??= []).push(p);
      waiting[p]++;
    }
    if (!waiting[p]) ready.push(p);
  }
  const label = (p) => packages[p].name + "@" + selected[p].text;
  while (ready.items.length) {
    const p = ready.pop();
    count--;
    out.push(label(p));
    const { start, end } = selected[p].deps;
    for (let i = start; i < end; i++) out.push(" ", label(edges[i].pkg));
    out.push("\n");
    if (dependents[p])
      for (const q of dependents[p]) if (--waiting[q] === 0) ready.push(q);
  }
  if (count) throw new RangeError("cyclic plan");
  out.push(".\n");
}

module.exports = function run(mode, data) {
  if (mode !== "resolve") throw new RangeError("bad mode");
  const db = new Index(data),
    out = [];
  for (const { name, version, deps } of db.projects) {
    const solver = new Solver(db);
    out.push("# ", name, "@", version, "\n");
    if (solver.solve(deps)) writePlan(solver, deps, out);
    else out.push("!\n");
  }
  return Buffer.from(out.join(""));
};
