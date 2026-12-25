"use strict";

// Bit zero means absent, the remaining bits follow release order.
function highest(mask) {
  const high = Number(mask >> 32n);
  return high ? 62 - Math.clz32(high) : 30 - Math.clz32(Number(mask));
}

class Solver {
  constructor(db) {
    this.db = db;
    this.domains = db.packages.map((p) => p.universe);
    this.expanded = new BigUint64Array(db.n);
    this.latest = new Int32Array(db.n).fill(-1);
    this.heads = new Int32Array(db.n).fill(-1);
    this.seen = new Uint8Array(db.n);
    this.touched = [];
    this.history = [];
    this.clauses = [];
    this.terms = [];
    this.pending = [];
    this.level = 0;
  }
  add(terms) {
    const id = this.clauses.length,
      start = this.terms.length;
    for (const { pkg, mask } of terms) {
      if (mask === this.db.packages[pkg].universe) continue;
      const previous = this.heads[pkg];
      this.heads[pkg] = this.terms.length;
      this.terms.push({ pkg, mask, id, previous });
    }
    this.clauses.push({ start, end: this.terms.length });
    this.pending.push(id);
  }
  assign(pkg, mask, cause) {
    if (!this.seen[pkg]) {
      this.seen[pkg] = 1;
      this.touched.push(pkg);
    }
    this.history.push({
      pkg,
      previous: this.latest[pkg],
      before: this.domains[pkg],
      cause,
      level: this.level,
    });
    this.latest[pkg] = this.history.length - 1;
    this.domains[pkg] = mask;
    for (let i = this.heads[pkg]; i >= 0; i = this.terms[i].previous)
      this.pending.push(this.terms[i].id);
  }
  propagate(id) {
    const { start, end } = this.clauses[id];
    let unit = null;
    for (let i = start; i < end; i++) {
      const t = this.terms[i],
        m = this.domains[t.pkg];
      if (!(m & t.mask)) return true;
      if (m & ~t.mask) {
        if (unit) return true;
        unit = t;
      }
    }
    if (!unit) return false;
    this.assign(unit.pkg, this.domains[unit.pkg] & ~unit.mask, id);
    return true;
  }
  backtrack(target) {
    while (this.history.length && this.history.at(-1).level > target) {
      const { pkg, previous, before } = this.history.pop();
      this.domains[pkg] = before;
      this.latest[pkg] = previous;
    }
    this.level = target;
    this.pending.length = this.clauses.length;
    for (let i = 0; i < this.pending.length; i++) this.pending[i] = i;
  }
  derive(conflict, pivot, cause) {
    const { start, end } = this.clauses[cause];
    let found = false;
    for (let i = start; i < end; i++) {
      const { pkg, mask } = this.terms[i];
      if (pkg === pivot) found = true;
      const old = conflict.find((t) => t.pkg === pkg);
      if (!old) conflict.push({ pkg, mask });
      else if (pkg === pivot) old.mask |= mask;
      else old.mask &= mask;
    }
    if (!found) throw new RangeError("missing pivot");
    return conflict.filter((t) => t.mask !== this.db.packages[t.pkg].universe);
  }
  resolve(id) {
    const { start, end } = this.clauses[id];
    let conflict = this.terms
      .slice(start, end)
      .map(({ pkg, mask }) => ({ pkg, mask }));
    let derived = false;
    while (conflict.length) {
      let pivot = -1,
        latest = -1,
        previous = 0;
      for (const { pkg, mask } of conflict) {
        // Find the earliest assignment satisfying this term.
        let i = this.latest[pkg];
        while (i >= 0 && !(this.history[i].before & ~mask))
          i = this.history[i].previous;
        if (i < 0) throw new RangeError("missing satisfier");
        if (i > latest) {
          if (latest >= 0)
            previous = Math.max(previous, this.history[latest].level);
          latest = i;
          pivot = pkg;
        } else previous = Math.max(previous, this.history[i].level);
      }
      const last = this.history[latest];
      if (previous < last.level) {
        this.backtrack(previous);
        if (derived) this.add(conflict);
        return true;
      }
      if (last.cause < 0) throw new RangeError("missing cause");
      conflict = this.derive(conflict, pivot, last.cause);
      derived = true;
    }
    return false;
  }
  forbid(e) {
    return { pkg: e.pkg, mask: this.db.packages[e.pkg].universe ^ e.allowed };
  }
  solve(roots) {
    const { edges, packages, releases, n } = this.db;
    for (let i = roots.start; i < roots.end; i++)
      this.add([this.forbid(edges[i])]);
    for (;;) {
      while (this.pending.length) {
        const id = this.pending.pop();
        if (!this.propagate(id) && !this.resolve(id)) return false;
      }
      let p = n;
      for (const q of this.touched) {
        const m = this.domains[q];
        if (!(m & 1n) && (m & (m - 1n) || !(this.expanded[q] & m)))
          p = Math.min(p, q);
      }
      if (p === n) return true;
      const version = highest(this.domains[p]),
        bit = 2n << BigInt(version);
      if (this.domains[p] !== bit) {
        this.level++;
        this.assign(p, bit, -1);
      }
      if (this.expanded[p] & bit) continue;
      this.expanded[p] |= bit;
      const { start, end } = releases[packages[p].start + version].deps;
      for (let i = start; i < end; i++)
        this.add([{ pkg: p, mask: bit }, this.forbid(edges[i])]);
    }
  }
}
module.exports = { Solver, highest };
