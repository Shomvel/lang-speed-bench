"use strict";
const ATOM = 0,
  STR = 1,
  ESC = 2,
  KEY = 3,
  ESC_KEY = 4,
  OBJECT = 5,
  ARRAY = 6,
  END_OBJECT = 7,
  END_ARRAY = 8;
function check(ok) {
  if (!ok) throw new RangeError("invalid JSON");
}
function digit(c) {
  return c >= 48 && c <= 57;
}
class Bytes {
  constructor(hint) {
    this.data = Buffer.alloc(hint);
    this.size = 0;
  }
  grow(n) {
    const data = Buffer.alloc(Math.max(n, this.data.length * 2));
    data.set(this.data.subarray(0, this.size));
    this.data = data;
  }
  put(c) {
    if (this.size === this.data.length) this.grow(this.size + 1);
    this.data[this.size++] = c;
  }
  copy(data, start, length) {
    if (this.size + length > this.data.length) this.grow(this.size + length);
    for (let i = start; i < start + length; i++)
      this.data[this.size++] = data[i];
  }
  ascii(s) {
    for (let i = 0; i < s.length; i++) this.put(s.charCodeAt(i));
  }
}

class Parser {
  constructor(src, hint) {
    this.src = src;
    this.pos = 0;
    this.tape = new Uint32Array(4096 * 4);
    this.size = 0;
    this.stack = new Uint32Array(512);
    this.arena = new Bytes(4096);
    this.out = new Bytes(hint);
  }
  at() {
    return this.src[this.pos];
  }
  eat(c) {
    if (this.at() !== c) return false;
    this.pos++;
    return true;
  }
  ws() {
    while (
      this.at() === 32 ||
      this.at() === 13 ||
      this.at() === 9 ||
      this.at() === 10
    )
      this.pos++;
  }
  push(kind, off = 0, len = 0) {
    // kind, offset, length, exclusive next (in words)
    const i = this.size;
    if (i === this.tape.length) {
      const hint =
        i === 16384
          ? 4 *
            Math.min(1 << 20, Math.max(8192, Math.ceil(this.src.length / 4)))
          : 2 * i;
      const tape = new Uint32Array(hint);
      tape.set(this.tape);
      this.tape = tape;
    }
    this.tape[i] = kind;
    this.tape[i + 1] = off;
    this.tape[i + 2] = len;
    this.size = this.tape[i + 3] = i + 4;
  }
  hex4() {
    let n = 0;
    for (let i = 0; i < 4; i++) {
      let c = this.src[this.pos++];
      if (digit(c)) n = 16 * n + c - 48;
      else {
        c |= 32;
        check(c >= 97 && c <= 102);
        n = 16 * n + c - 87;
      }
    }
    return n;
  }
  escape() {
    const c = this.src[this.pos++],
      a = this.arena;
    switch (c) {
      case 34:
      case 92:
      case 47:
        return a.put(c);
      case 98:
        return a.put(8);
      case 116:
        return a.put(9);
      case 110:
        return a.put(10);
      case 102:
        return a.put(12);
      case 114:
        return a.put(13);
      case 117:
        break;
      default:
        throw new RangeError("bad escape");
    }
    let cp = this.hex4();
    if (cp >= 0xd800 && cp < 0xdc00) {
      check(this.eat(92) && this.eat(117));
      const lo = this.hex4();
      check(lo >= 0xdc00 && lo <= 0xdfff);
      cp = 65536 + (cp - 0xd800) * 1024 + lo - 0xdc00;
    } else check(cp < 0xdc00 || cp > 0xdfff);
    if (cp < 128) return a.put(cp);
    if (cp < 2048) a.put(192 | (cp >> 6));
    else {
      if (cp < 65536) a.put(224 | (cp >> 12));
      else {
        a.put(240 | (cp >> 18));
        a.put(128 | ((cp >> 12) & 63));
      }
      a.put(128 | ((cp >> 6) & 63));
    }
    a.put(128 | (cp & 63));
  }
  stringToken(kind) {
    check(this.eat(34));
    const start = this.pos,
      base = this.arena.size;
    let segment = start;
    while (this.pos < this.src.length) {
      const c = this.src[this.pos++];
      check(c >= 32);
      if (c === 34 || c === 92) {
        if (c === 34 && segment === start)
          return this.push(kind, start, this.pos - 1 - start);
        this.arena.copy(this.src, segment, this.pos - 1 - segment);
        if (c === 34) return this.push(kind + 1, base, this.arena.size - base);
        this.escape();
        segment = this.pos;
      } else if (c >= 128) {
        const first = this.at();
        check(
          c >= 194 &&
            c <= 244 &&
            !(
              (c === 224 && first < 160) ||
              (c === 237 && first >= 160) ||
              (c === 240 && first < 144) ||
              (c === 244 && first >= 144)
            ),
        );
        for (let n = c < 224 ? 1 : c < 240 ? 2 : 3; n; n--)
          check((this.src[this.pos++] & 192) === 128);
      }
    }
    throw new RangeError("unterminated string");
  }
  digits() {
    check(digit(this.at()));
    while (digit(this.at())) this.pos++;
  }
  atom() {
    const start = this.pos,
      c = this.at();
    if (c === 116 || c === 110 || c === 102) {
      const lit = c === 116 ? "true" : c === 110 ? "null" : "false";
      for (let j = 0; j < lit.length; j++) check(this.eat(lit.charCodeAt(j)));
    } else {
      this.eat(45);
      if (!this.eat(48)) this.digits();
      if (this.eat(46)) this.digits();
      if (this.eat(69) || this.eat(101)) {
        if (!this.eat(43)) this.eat(45);
        this.digits();
      }
    }
    this.push(ATOM, start, this.pos - start);
  }

  parseValue() {
    this.size = this.arena.size = 0;
    let depth = 0;
    while (true) {
      if (depth && this.tape[this.stack[depth - 1]] === OBJECT) {
        this.stringToken(KEY);
        this.ws();
        check(this.eat(58));
        this.ws();
      }
      if (this.at() === 123 || this.at() === 91) {
        const object = this.at() === 123;
        check(depth < this.stack.length);
        this.stack[depth++] = this.size;
        this.push(object ? OBJECT : ARRAY);
        this.pos++;
        this.ws();
        if (this.at() !== (object ? 125 : 93)) continue;
      } else if (this.at() === 34) this.stringToken(STR);
      else this.atom();
      while (true) {
        if (!depth) return;
        this.ws();
        if (this.eat(44)) {
          this.ws();
          break;
        }
        const open = this.stack[--depth],
          object = this.tape[open] === OBJECT;
        check(this.eat(object ? 125 : 93));
        this.push(object ? END_OBJECT : END_ARRAY);
        this.tape[open + 3] = this.size;
      }
    }
  }
  data(i) {
    return this.tape[i] === ESC || this.tape[i] === ESC_KEY
      ? this.arena.data
      : this.src;
  }
  field(i, name) {
    const t = this.tape;
    if (i < 0 || t[i] !== OBJECT) return -1;
    keys: for (let j = i + 4; j + 4 < t[i + 3]; j = t[j + 7]) {
      if (t[j + 2] !== name.length) continue;
      const data = this.data(j);
      for (let k = 0; k < name.length; k++)
        if (data[t[j + 1] + k] !== name.charCodeAt(k)) continue keys;
      return j + 4;
    }
    return -1;
  }
  bytes(i) {
    this.out.copy(this.data(i), this.tape[i + 1], this.tape[i + 2]);
  }
  quote(i) {
    const data = this.data(i),
      start = this.tape[i + 1],
      end = start + this.tape[i + 2],
      out = this.out;
    out.put(34);
    for (let j = start; j < end; j++) {
      const c = data[j];
      switch (c) {
        case 34:
        case 92:
          out.put(92);
          out.put(c);
          break;
        case 8:
          out.ascii("\\b");
          break;
        case 9:
          out.ascii("\\t");
          break;
        case 10:
          out.ascii("\\n");
          break;
        case 12:
          out.ascii("\\f");
          break;
        case 13:
          out.ascii("\\r");
          break;
        default:
          if (c < 32 || c === 127) {
            out.ascii("\\u00");
            out.put("0123456789abcdef".charCodeAt(c >> 4));
            out.put("0123456789abcdef".charCodeAt(c & 15));
          } else out.put(c);
      }
    }
    out.put(34);
  }

  emit(i) {
    const out = this.out;
    if (i < 0) return out.ascii("null");
    let comma = false;
    for (const end = this.tape[i + 3]; i < end; i += 4) {
      const k = this.tape[i];
      if (comma && k !== END_OBJECT && k !== END_ARRAY) out.put(44);
      comma = k !== KEY && k !== ESC_KEY && k !== OBJECT && k !== ARRAY;
      switch (k) {
        case OBJECT:
          out.put(123);
          break;
        case ARRAY:
          out.put(91);
          break;
        case END_OBJECT:
          out.put(125);
          break;
        case END_ARRAY:
          out.put(93);
          break;
        case ATOM:
          this.bytes(i);
          break;
        default:
          this.quote(i);
          if (k === KEY || k === ESC_KEY) out.put(58);
      }
    }
  }
  isString(i) {
    return i >= 0 && (this.tape[i] === STR || this.tape[i] === ESC);
  }
  query(mode) {
    const out = this.out;
    if (mode === "compact") this.emit(0);
    else if (mode === "name") {
      const i = this.field(this.field(0, "user"), "name");
      if (this.isString(i)) this.bytes(i);
      else this.emit(i);
    } else if (mode === "select") {
      const i = this.field(0, "status"),
        t = this.tape;
      if (
        i < 0 ||
        t[i + 2] < 3 ||
        (t[i + 2] === 3 && this.data(i)[t[i + 1]] < 52)
      )
        return;
      out.ascii('{"id":');
      this.emit(this.field(this.field(0, "user"), "id"));
      out.ascii(',"path":');
      this.emit(this.field(0, "path"));
      out.ascii(',"ms":');
      this.emit(this.field(0, "ms"));
      out.put(125);
    } else {
      check(mode === "entries" && this.tape[0] === ARRAY);
      out.put(123);
      for (let i = 4; i + 4 < this.size; i = this.tape[i + 3]) {
        if (i !== 4) out.put(44);
        const key = this.field(i, "key");
        check(this.isString(key));
        this.emit(key);
        out.put(58);
        this.emit(this.field(i, "value"));
      }
      out.put(125);
    }
    out.put(10);
  }
}

module.exports = function jq(mode, src) {
  check(src.length <= 0x7fffffff);
  const p = new Parser(
    src,
    mode === "name" || mode === "select" ? src.length >>> 3 : src.length,
  );
  p.ws();
  while (p.pos < src.length) {
    p.parseValue();
    p.query(mode);
    const end = p.pos;
    p.ws();
    check(end !== p.pos || end === src.length);
  }
  return p.out.data.subarray(0, p.out.size);
};
