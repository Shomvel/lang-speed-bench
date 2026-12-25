"use strict";
function check(ok) {
  if (!ok) throw new RangeError("invalid package index");
}

function parseVersion(text, release = false) {
  const fields = text.split(".");
  check(fields.length <= 3 && (!release || fields.length === 3));
  const v = [0, 0, 0];
  for (let i = 0; i < fields.length; i++) {
    const field = fields[i];
    check(
      field.length > 0 &&
        field.length <= 8 &&
        (field.length === 1 || field[0] !== "0"),
    );
    for (let k = 0; k < field.length; k++) {
      const d = field.charCodeAt(k) - 48;
      check(d >= 0 && d <= 9);
      v[i] = v[i] * 10 + d;
    }
  }
  return { v, n: fields.length };
}
function compare(a, b) {
  return a[0] - b[0] || a[1] - b[1] || a[2] - b[2];
}
function after(v, i) {
  const w = v.slice();
  w[i]++;
  w.fill(0, i + 1);
  return w;
}

function interval(req) {
  let lo = [0, 0, 0],
    hi = [100000000, 0, 0];
  if (req === "*") return { lo, hi };
  for (const part of req.split(",")) {
    let i = 0;
    while (i < part.length && (part[i] < "0" || part[i] > "9")) i++;
    const { v, n } = parseVersion(part.slice(i));
    let a = lo,
      b = hi;
    switch (part.slice(0, i)) {
      case "":
      case "^":
        a = v;
        b = after(v, v[0] || n === 1 ? 0 : v[1] || n === 2 ? 1 : 2);
        break;
      case "=":
        a = v;
        b = after(v, n - 1);
        break;
      case "~":
        a = v;
        b = after(v, n === 1 ? 0 : 1);
        break;
      case ">":
        a = after(v, n - 1);
        break;
      case ">=":
        a = v;
        break;
      case "<=":
        b = after(v, n - 1);
        break;
      case "<":
        b = v;
        break;
      default:
        throw new RangeError("bad comparator");
    }
    if (compare(a, lo) > 0) lo = a;
    if (compare(b, hi) < 0) hi = b;
  }
  return { lo, hi };
}

class Index {
  constructor(data) {
    this.src = data.toString("latin1");
    this.pos = 0;
    const b = Math.min(data.length, 24 << 20);
    this.packages = new Array(b >>> 9);
    this.releases = new Array(Math.floor(b / 96));
    this.edges = new Array(Math.floor(b / 24));
    this.n = this.nr = this.ne = 0;
    this.projects = [];
    this.expect("[");
    this.expect("[");
    while (!this.eat("]")) {
      if (this.n !== 0) this.expect(",");
      this.readPackage();
    }
    this.expect(",");
    this.expect("[");
    while (!this.eat("]")) {
      if (this.projects.length) this.expect(",");
      this.expect("[");
      const name = this.token(true);
      this.expect(",");
      const version = this.token(false);
      parseVersion(version, true);
      this.expect(",");
      this.projects.push({ name, version, deps: this.deps("") });
      this.expect("]");
    }
    this.expect("]");
    check(this.pos === data.length && this.n && this.projects.length);
    this.packages.length = this.n;
    this.releases.length = this.nr;
    this.edges.length = this.ne;
    this.link();
  }
  eat(c) {
    if (this.src[this.pos] !== c) return false;
    this.pos++;
    return true;
  }
  expect(c) {
    check(this.eat(c));
  }
  token(name) {
    this.expect('"');
    const start = this.pos;
    while (this.pos < this.src.length && this.src[this.pos] !== '"') {
      const c = this.src.charCodeAt(this.pos++);
      if (name)
        check(
          (c >= 97 && c <= 122) ||
            (c >= 65 && c <= 90) ||
            (c >= 48 && c <= 57) ||
            c === 45 ||
            c === 95,
        );
      else check(c >= 33 && c <= 126 && c !== 92);
    }
    check(start < this.pos);
    const s = this.src.slice(start, this.pos);
    this.expect('"');
    return s;
  }
  deps(owner) {
    this.expect("[");
    const start = this.ne;
    let prev = "";
    while (!this.eat("]")) {
      if (prev) this.expect(",");
      this.expect("[");
      const name = this.token(true);
      check(name !== owner && name > prev);
      prev = name;
      this.expect(",");
      const req = this.token(false);
      this.expect("]");
      this.edges[this.ne++] = { name, req, pkg: 0, allowed: 0n };
    }
    return { start, end: this.ne };
  }

  readPackage() {
    this.expect("[");
    const name = this.token(true);
    check(!this.n || this.packages[this.n - 1].name < name);
    this.expect(",");
    this.expect("[");
    const start = this.nr;
    while (!this.eat("]")) {
      const count = this.nr - start;
      check(count < 62);
      if (count) this.expect(",");
      this.expect("[");
      const text = this.token(false);
      const { v } = parseVersion(text, true);
      check(!count || compare(this.releases[this.nr - 1].version, v) < 0);
      this.expect(",");
      const deps = this.deps(name);
      this.expect("]");
      this.releases[this.nr++] = { text, version: v, deps };
    }
    this.expect("]");
    check(this.nr > start);
    this.packages[this.n++] = {
      name,
      start,
      end: this.nr,
      universe: (2n << BigInt(this.nr - start)) - 1n,
    };
  }
  link() {
    for (const edge of this.edges) {
      let low = 0,
        high = this.n;
      while (low < high) {
        const mid = (low + high) >>> 1;
        if (this.packages[mid].name < edge.name) low = mid + 1;
        else high = mid;
      }
      check(low < this.n && this.packages[low].name === edge.name);
      edge.pkg = low;
      const p = this.packages[low],
        { lo, hi } = interval(edge.req);
      for (let i = p.start; i < p.end; i++) {
        const v = this.releases[i].version;
        if (compare(v, lo) >= 0 && compare(v, hi) < 0)
          edge.allowed |= 2n << BigInt(i - p.start);
      }
    }
  }
}

module.exports = Index;
