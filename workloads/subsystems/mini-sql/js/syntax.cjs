"use strict";
const { check } = require("./catalog.cjs");
function digit(c) {
  return c >= 48 && c <= 57;
}
function alpha(c) {
  return c === 95 || (c >= 65 && c <= 90) || (c >= 97 && c <= 122);
}

class Query {
  step() {
    const sql = this.sql;
    while (this.pos < sql.length && " \t\r\n".includes(sql[this.pos]))
      this.pos++;
    if (this.pos === sql.length) {
      this.tok = "";
      return;
    }
    const start = this.pos,
      c = sql.charCodeAt(this.pos++);
    if (alpha(c)) {
      while (alpha(sql.charCodeAt(this.pos)) || digit(sql.charCodeAt(this.pos)))
        this.pos++;
    } else if (digit(c)) {
      while (digit(sql.charCodeAt(this.pos))) this.pos++;
    } else if (c === 39) {
      const end = sql.indexOf("'", this.pos);
      check(end >= 0);
      this.pos = end + 1;
    } else if ((c === 60 || c === 62) && sql[this.pos] === "=") this.pos++;
    this.tok = sql.slice(start, this.pos);
    if (alpha(c)) this.tok = this.tok.toLowerCase();
  }
  eat(s) {
    if (this.tok !== s) return false;
    this.step();
    return true;
  }
  expect(s) {
    check(this.eat(s));
  }
  name() {
    const s = this.tok;
    check(alpha(s.charCodeAt(0)));
    this.step();
    return s;
  }
  number() {
    check(digit(this.tok.charCodeAt(0)));
    const x = Number(this.tok);
    check(x <= 0xffffffff);
    this.step();
    return x;
  }
  alias() {
    const k = this.aliases.get(this.name());
    check(k !== undefined);
    return k;
  }
  expr(code, min, depth) {
    check(depth < 16 && code.length < 64);
    if (this.eat("(")) {
      this.expr(code, 0, depth + 1);
      this.expect(")");
    } else if (digit(this.tok.charCodeAt(0)))
      code.push({ op: "literal", value: BigInt(this.number()) });
    else code.push({ op: "column", name: this.name(), col: null });
    for (;;) {
      const op = this.tok;
      const prec =
        op === "+" || op === "-" ? 1 : op === "*" || op === "/" ? 2 : 0;
      if (prec <= min) return;
      this.step();
      this.expr(code, prec, depth + 1);
      check(code.length < 64);
      code.push({ op });
    }
  }
  field() {
    check(this.fields.length < 16);
    let agg = "key";
    if (["sum", "avg", "count"].includes(this.tok)) {
      agg = this.tok;
      this.step();
      this.expect("(");
    }
    const code = [];
    if (agg === "count") this.expect("*");
    else this.expr(code, 0, 0);
    if (agg !== "key") this.expect(")");
    let alias;
    if (this.eat("as")) alias = this.name();
    else {
      check(agg === "key" && code.length === 1 && code[0].op === "column");
      alias = code[0].name;
    }
    check(!this.aliases.has(alias));
    this.aliases.set(alias, this.fields.length);
    this.fields.push({ agg, code, text: false });
  }

  constructor(sql) {
    this.sql = sql;
    this.pos = 0;
    this.aliases = new Map();
    this.fields = [];
    this.joins = [];
    this.filters = [];
    this.keys = [];
    this.order = [];
    this.step();
    this.expect("select");
    do {
      this.field();
    } while (this.eat(","));
    this.expect("from");
    this.base = this.name();
    while (this.eat("join")) {
      const name = this.name(),
        keys = [];
      this.expect("on");
      do {
        check(keys.length < 2);
        const a = this.name();
        this.expect("=");
        keys.push([a, this.name()]);
      } while (this.eat("and"));
      this.joins.push({ name, keys });
    }
    if (this.eat("where")) {
      do {
        const name = this.name(),
          op = this.tok;
        check(["=", "<", "<=", ">", ">=", "like"].includes(op));
        this.step();
        let literal = null,
          value = 0;
        if (this.tok.startsWith("'")) {
          literal = this.tok.slice(1, -1);
          this.step();
        } else value = this.number();
        this.filters.push({ name, op, literal, value });
      } while (this.eat("and"));
    }
    if (this.eat("group")) {
      this.expect("by");
      do {
        this.keys.push(this.alias());
      } while (this.eat(","));
    }
    if (this.eat("order")) {
      this.expect("by");
      do {
        const k = this.alias();
        check(this.fields[k].agg !== "avg");
        const desc = this.eat("desc");
        if (!desc) this.eat("asc");
        this.order.push({ k, desc });
      } while (this.eat(","));
    }
    this.limit = this.eat("limit") ? this.number() : 1000000;
    this.eat(";");
    check(this.tok === "");
  }
}
module.exports = Query;
