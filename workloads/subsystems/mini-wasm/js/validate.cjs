"use strict";
const { check, scalar, I32, I64, F32, F64 } = require("./binary.cjs");

// Type, sign extension and log2(width) for opcodes 0x28 through 0x3e.
const MEMORY_SHAPE = [
  0x7f02, 0x7e03, 0x7d02, 0x7c03, 0x7f04, 0x7f00, 0x7f05, 0x7f01, 0x7e04,
  0x7e00, 0x7e05, 0x7e01, 0x7e06, 0x7e02, 0x7f02, 0x7e03, 0x7d02, 0x7c03,
  0x7f00, 0x7f01, 0x7e00, 0x7e01, 0x7e02,
];
const CONVERT_FROM = [
  I64,
  F32,
  F32,
  F64,
  F64,
  I32,
  I32,
  F32,
  F32,
  F64,
  F64,
  I32,
  I32,
  I64,
  I64,
  F64,
  I32,
  I32,
  I64,
  I64,
  F32,
  F32,
  F64,
  I32,
  I64,
];
const CONVERT_TO = [
  I32,
  I32,
  I32,
  I32,
  I32,
  I64,
  I64,
  I64,
  I64,
  I64,
  I64,
  F32,
  F32,
  F32,
  F32,
  F32,
  F64,
  F64,
  F64,
  F64,
  F64,
  I32,
  I64,
  F32,
  F64,
];

class Validator {
  constructor(f) {
    this.f = f;
    this.locals = Array.from(f.sig.params);
    this.types = [];
    this.controls = [];
    this.code = f.code = [];
    this.labels = f.labels = [];
    this.jumps = f.jumps = [];
  }
  pop() {
    const c = this.controls.at(-1);
    if (this.types.length === c.height) {
      check(c.dead);
      return 0;
    }
    return this.types.pop();
  }
  expect(t) {
    if (t) {
      const x = this.pop();
      check(!x || t === x);
    }
  }
  push(t) {
    if (t) this.types.push(t);
  }
  diverge() {
    const c = this.controls.at(-1);
    this.types.length = c.height;
    c.dead = true;
  }
  open(kind, result) {
    const pc = this.code.length,
      height = this.types.length,
      label = this.labels.length;
    this.controls.push({
      kind,
      result,
      label,
      height,
      branch: pc,
      dead: false,
    });
    this.labels.push({ pc, height, result: kind === 3 ? 0 : result });
    if (kind === 4) this.code.push({ op: 4, arg: 0, aux: 0 });
  }
  close(op) {
    const c = this.controls.at(-1);
    this.expect(c.result);
    check(this.types.length === c.height);
    const pc = this.code.length;
    if (op === 5) {
      check(c.kind === 4);
      this.code[c.branch].arg = pc + 1;
      this.code.push({ op: 5, arg: 0, aux: 0 });
      c.kind = 5;
      c.branch = pc;
      c.dead = false;
      return;
    }
    check(c.kind !== 4 || !c.result);
    if (c.kind === 4 || c.kind === 5) this.code[c.branch].arg = pc;
    if (c.kind !== 3) this.labels[c.label].pc = pc;
    if (!c.kind) this.code.push({ op: 15, arg: 0, aux: 0 });
    this.controls.pop();
    this.push(c.result);
  }

  branch(r, ins) {
    const { op } = ins;
    if (op !== 12) this.expect(I32);
    const start = this.jumps.length,
      n = op === 14 ? r.index() : 0;
    check(n < r.remaining);
    let result = 0,
      label = 0;
    for (let i = 0; i <= n; i++) {
      const depth = r.index();
      check(depth < this.controls.length);
      label = this.controls[this.controls.length - 1 - depth].label;
      const type = this.labels[label].result;
      check(i === 0 || result === type);
      result = type;
      if (op === 14) this.jumps.push(label);
    }
    this.expect(result);
    if (op === 13) this.push(result);
    else this.diverge();
    ins.arg = op === 14 ? start : label;
    ins.aux = n;
  }
  call(sig) {
    for (let i = sig.params.length - 1; i >= 0; i--) this.expect(sig.params[i]);
    this.push(sig.result);
  }
  number(ins) {
    const { op } = ins;
    check(op >= 69 && op <= 191);
    let from,
      to,
      n = 2;
    if (op <= 102) {
      from = op <= 79 ? I32 : op <= 90 ? I64 : op <= 96 ? F32 : F64;
      if (op === 69 || op === 80) n = 1;
      to = I32;
    } else if (op <= 166) {
      from = to = op <= 120 ? I32 : op <= 138 ? I64 : op <= 152 ? F32 : F64;
      if (
        op <= 105 ||
        (op >= 121 && op <= 123) ||
        (op >= 139 && op <= 145) ||
        (op >= 153 && op <= 159)
      )
        n = 1;
    } else {
      from = CONVERT_FROM[op - 167];
      to = CONVERT_TO[op - 167];
      n = 1;
    }
    if (n === 2) this.expect(from);
    this.expect(from);
    this.push(to);
    ins.aux = n;
  }

  lower(r) {
    const { f, locals } = this,
      m = f.owner;
    const groups = r.index();
    check(groups <= r.remaining);
    for (let i = 0; i < groups; i++) {
      const n = r.index(),
        t = r.next();
      check(scalar(t) && n <= 65536 - locals.length);
      for (let k = 0; k < n; k++) locals.push(t);
    }
    f.locals = locals;
    this.open(0, f.sig.result);
    while (this.controls.length) {
      const op = r.next();
      const ins = { op, arg: 0, aux: 0 };
      if (op === 0) this.diverge();
      else if (op === 1) continue;
      else if (op <= 4) {
        if (op === 4) this.expect(I32);
        const t = r.next();
        check(t === 64 || scalar(t));
        this.open(op, t === 64 ? 0 : t);
        continue;
      } else if (op === 5 || op === 11) {
        this.close(op);
        continue;
      } else if (op >= 12 && op <= 14) this.branch(r, ins);
      else if (op === 15) {
        this.expect(f.sig.result);
        this.diverge();
      } else if (op === 16) {
        ins.arg = r.ref(m.funcs);
        this.call(ins.arg.sig);
      } else if (op === 17) {
        ins.arg = r.ref(m.types);
        check(m.table && r.next() === 0);
        this.expect(I32);
        this.call(ins.arg);
      } else if (op === 26) this.pop();
      else if (op === 27) {
        this.expect(I32);
        const y = this.pop(),
          x = this.pop();
        check(x === y || !x || !y);
        this.types.push(x | y);
      } else if (op >= 32 && op <= 34) {
        ins.arg = r.index();
        check(ins.arg < locals.length);
        const t = locals[ins.arg];
        if (op !== 32) this.expect(t);
        if (op !== 33) this.push(t);
      } else if (op === 35 || op === 36) {
        const g = (ins.arg = r.ref(m.globals));
        if (op === 35) this.push(g.t);
        else {
          check(g.mutable);
          this.expect(g.t);
        }
      } else if (op >= 40 && op <= 62) {
        ins.aux = MEMORY_SHAPE[op - 40];
        check(m.mem && r.index() <= (ins.aux & 3));
        ins.arg = r.index();
        if (op >= 54) this.expect(ins.aux >> 8);
        this.expect(I32);
        if (op < 54) this.push(ins.aux >> 8);
      } else if (op === 63 || op === 64) {
        check(m.mem && r.next() === 0);
        if (op === 64) this.expect(I32);
        this.push(I32);
      } else if (op >= 65 && op <= 68) {
        ins.arg = r.literal(op);
        this.push(192 - op);
      } else this.number(ins);
      this.code.push(ins);
    }
    check(!r.remaining);
  }
}
module.exports = function lower(f, r) {
  new Validator(f).lower(r);
};
