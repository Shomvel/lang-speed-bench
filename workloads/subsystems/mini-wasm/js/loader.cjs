"use strict";
const {
  Reader,
  check,
  scalar,
  wide,
  sameType,
  I32,
  PAGE,
  MAX_ARENA,
  INVALID,
  LINK,
  EXHAUSTED,
} = require("./binary.cjs");
const lower = require("./validate.cjs");

class Module {
  constructor(store) {
    this.store = store;
    this.types = [];
    this.funcs = [];
    this.globals = [];
    this.table = null;
    this.mem = null;
    this.start = null;
    this.importedFuncs = 0;
    this.importedGlobals = 0;
    this.bodies = 0;
    this.segments = [];
    this.exports = new Map();
    this.missing = false;
  }
  initializer(r, t) {
    const op = r.next();
    let bits;
    if (op === 35) {
      const index = r.index();
      check(index < this.importedGlobals);
      const g = this.globals[index];
      check(g.t === t && !g.mutable);
      bits = g.bits;
    } else {
      check(op === 192 - t);
      bits = r.literal(op);
    }
    check(r.next() === 11);
    return bits;
  }
  region(r, kind, importing, source) {
    const mem = kind === 2;
    check(mem ? !this.mem : !this.table && r.next() === 112);
    const flag = r.next();
    check(flag <= 1);
    const low = r.index(),
      high = flag ? r.index() : 2 ** 32;
    check(low <= high && (!mem || (low <= 65536 && (!flag || high <= 65536))));
    let reg = { size: low, maximum: high, offset: 0, elements: null };
    const s = this.store;
    if (importing) {
      if (!source || source.size < low || source.maximum > high)
        this.missing = true;
      else reg = source;
    } else if (mem) {
      if (s.used + low * PAGE > MAX_ARENA) throw EXHAUSTED;
      reg.offset = s.used;
      s.reserve(s.used + low * PAGE);
    } else {
      if (s.slots + low > 1 << 20) throw EXHAUSTED;
      s.slots += low;
      reg.elements = new Array(low).fill(null);
    }
    if (mem) this.mem = reg;
    else this.table = reg;
  }
  readImport(r) {
    const owner = r.name(r.index()),
      key = r.name(r.index()),
      kind = r.next();
    check(kind <= 3);
    const item = this.store.names.get(owner)?.get(key);
    let target = item?.kind === kind ? item.target : null;
    // Keep declared types for validation, including unresolved imports.
    if (kind === 0) {
      const sig = r.ref(this.types);
      if (!target || !sameType(sig, target.sig)) {
        this.missing = true;
        target = { sig, owner: this };
      }
      this.funcs.push(target);
      this.importedFuncs++;
    } else if (kind === 3) {
      const t = r.next(),
        mutable = r.next();
      check(scalar(t) && mutable <= 1);
      if (!target || target.t !== t || target.mutable !== mutable) {
        this.missing = true;
        target = { t, mutable, bits: wide(t) ? 0n : 0 };
      }
      this.globals.push(target);
      this.importedGlobals++;
    } else this.region(r, kind, true, target);
  }
  readExport(r) {
    const key = r.name(r.index()),
      kind = r.next();
    check(!this.exports.has(key));
    let target;
    switch (kind) {
      case 0:
        target = r.ref(this.funcs);
        break;
      case 1:
        check(r.index() === 0 && this.table);
        target = this.table;
        break;
      case 2:
        check(r.index() === 0 && this.mem);
        target = this.mem;
        break;
      case 3:
        target = r.ref(this.globals);
        break;
      default:
        throw INVALID;
    }
    this.exports.set(key, { kind, target });
  }
  segment(r, kind) {
    check(r.index() === 0);
    const at = this.initializer(r, I32),
      n = r.index();
    check(n <= r.remaining);
    if (kind === 9) {
      check(this.table);
      if (at + n > this.table.size) this.missing = true;
      const items = new Array(n);
      for (let i = 0; i < n; i++) items[i] = r.ref(this.funcs);
      this.segments.push({ at, items });
    } else {
      check(this.mem);
      if (at + n > this.mem.size * PAGE) this.missing = true;
      this.segments.push({ at, data: r.take(n) });
    }
  }
  section(r, kind) {
    if (kind === 0) {
      r.name(r.index());
      r.pos = r.data.length;
      return;
    }
    if (kind === 8) {
      this.start = r.ref(this.funcs);
      check(!this.start.sig.params.length && !this.start.sig.result);
      return;
    }
    const n = r.index();
    check(n <= r.remaining);
    if (kind === 10) check(n === this.funcs.length - this.importedFuncs);
    for (let i = 0; i < n; i++) {
      switch (kind) {
        case 1:
          this.types.push(r.signature());
          break;
        case 2:
          this.readImport(r);
          break;
        case 3:
          this.funcs.push({ sig: r.ref(this.types), owner: this });
          break;
        case 4:
        case 5:
          this.region(r, kind - 3, false, null);
          break;
        case 6: {
          const t = r.next(),
            mutable = r.next();
          check(scalar(t) && mutable <= 1);
          this.globals.push({ t, mutable, bits: this.initializer(r, t) });
          break;
        }
        case 7:
          this.readExport(r);
          break;
        case 9:
        case 11:
          this.segment(r, kind);
          break;
        case 10:
          lower(
            this.funcs[this.importedFuncs + this.bodies++],
            new Reader(r.take(r.index())),
          );
          break;
      }
    }
  }
  load(r) {
    check(r.word() === 0x6d736100 && r.word() === 1);
    let last = 0;
    while (r.remaining) {
      const kind = r.next();
      if (kind) {
        check(kind > last && kind <= 11);
        last = kind;
      }
      const part = new Reader(r.take(r.index()));
      this.section(part, kind);
      check(!part.remaining);
    }
    check(this.bodies === this.funcs.length - this.importedFuncs);
    if (this.missing) throw LINK;
    // Commit shared writes only once every segment is in bounds.
    for (const { at, items, data } of this.segments) {
      if (items)
        for (let i = 0; i < items.length; i++)
          this.table.elements[at + i] = items[i];
      else this.store.arena.set(data, this.mem.offset + at);
    }
    if (this.start) this.store.execute(this.start);
    return this.exports;
  }
}
module.exports = Module;
