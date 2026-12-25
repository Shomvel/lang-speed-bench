"use strict";

function check(ok) {
  if (!ok) throw new RangeError("invalid SQL1");
}

class Reader {
  constructor(data) {
    this.data = data;
    this.pos = 0;
  }
  number() {
    const value = this.data.readUInt32LE(this.pos);
    this.pos += 4;
    return value;
  }
  text() {
    const n = this.number(),
      start = this.pos;
    check(n <= 65536 && start + n <= this.data.length);
    this.pos += n;
    for (let i = start; i < this.pos; i++) check(this.data[i] < 128);
    return this.data.toString("ascii", start, this.pos);
  }
  name() {
    const s = this.text();
    check(s.length);
    return s.toLowerCase();
  }
}

class Column {
  constructor(r, table, rows, dictSize) {
    this.table = table;
    this.kind = r.number();
    check(this.kind <= 2 && r.pos + 4 * rows <= r.data.length);
    this.cells = new Uint32Array(rows);
    let high = 0;
    for (let i = 0; i < rows; i++) {
      const x = r.data.readUInt32LE(r.pos + 4 * i);
      this.cells[i] = x;
      high = Math.max(high, x);
    }
    r.pos += rows * 4;
    this.high = high;
    if (this.kind === 1) check(high < dictSize);
    if (this.kind === 2) this.buildIndex();
  }

  // Stable counting sort, then packed 64-row leaves and 32-way parents.
  buildIndex() {
    const { cells, high } = this;
    let low = high;
    for (const x of cells) low = Math.min(low, x);
    check(high - low <= 1000000);
    const offsets = new Uint32Array(high - low + 1);
    for (const x of cells) offsets[x - low]++;
    let sum = 0;
    for (let i = 0; i < offsets.length; i++) {
      const count = offsets[i];
      offsets[i] = sum;
      sum += count;
    }
    const rows = (this.rows = new Uint32Array(cells.length));
    for (let i = 0; i < cells.length; i++) rows[offsets[cells[i] - low]++] = i;
    const nodes = (this.nodes = []);
    for (let i = 0; i < rows.length; i += 64) {
      const last = Math.min(rows.length, i + 64) - 1;
      nodes.push({ high: cells[rows[last]], first: i });
    }
    this.leaves = nodes.length;
    for (let first = 0; nodes.length - first > 1; ) {
      const end = nodes.length;
      for (let i = first; i < end; i += 32) {
        const last = Math.min(i + 32, end) - 1;
        nodes.push({ high: nodes[last].high, first: i });
      }
      first = end;
    }
  }
  seek(key) {
    const { nodes, rows, cells, leaves } = this;
    let at = nodes.length - 1;
    if (nodes[at].high < key) return rows.length;
    while (at >= leaves) {
      at = nodes[at].first;
      while (nodes[at].high < key) at++;
    }
    let i = nodes[at].first;
    while (cells[rows[i]] < key) i++;
    return i;
  }
}

class Catalog {
  constructor(r) {
    check(r.number() === 0x314c5153);
    const n = r.number();
    check(n <= 100000);
    this.dict = new Array(n);
    for (let i = 0; i < n; i++) {
      this.dict[i] = r.text();
      check(!i || this.dict[i - 1] < this.dict[i]);
    }
    const nt = r.number();
    check(nt > 0 && nt <= 8);
    this.tables = new Map();
    this.columns = new Map();
    this.sizes = [];
    for (let t = 0; t < nt; t++) {
      const name = r.name(),
        rows = r.number(),
        count = r.number();
      check(
        !this.tables.has(name) &&
          rows > 0 &&
          rows <= 1000000 &&
          count > 0 &&
          count <= 32 &&
          this.columns.size + count <= 64,
      );
      this.tables.set(name, t);
      this.sizes.push(rows);
      for (let j = 0; j < count; j++) {
        const key = r.name();
        check(!this.columns.has(key));
        this.columns.set(key, new Column(r, t, rows, n));
      }
    }
  }
}
module.exports = { check, Reader, Catalog };
