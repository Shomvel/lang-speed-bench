"use strict";
const {
  wide,
  sameType,
  PAGE,
  MAX_ARENA,
  MAX_STACK,
  MAX_DEPTH,
  TRAP,
  EXHAUSTED,
} = require("./binary.cjs");
const numeric = require("./numeric.cjs");

// Stack slots contain raw bits: uint32 Numbers for i32/f32, uint64 BigInts
// for i64/f64. Keeping the bits intact also preserves noncanonical NaNs.
class Store {
  constructor() {
    this.stack = new Array(MAX_STACK + 1);
    this.frames = new Array(MAX_DEPTH);
    this.arena = Buffer.alloc(0);
    this.modules = [];
    this.names = new Map();
    this.used = this.slots = 0;
  }
  reset() {
    this.modules.length = 0;
    this.names.clear();
    this.frames.fill(null);
    this.used = this.slots = 0;
  }
  reserve(end) {
    if (end > this.arena.length) {
      const next = Buffer.alloc(
        Math.max(end, Math.min(MAX_ARENA, this.arena.length * 2)),
      );
      next.set(this.arena.subarray(0, this.used));
      this.arena = next;
    } else this.arena.fill(0, this.used, end);
    this.used = end;
  }
  grow(m, delta) {
    const old = m.size;
    if (!delta) return old;
    const size = old + delta;
    if (size > m.maximum || size > 65536) return 0xffffffff;
    const base = m.offset + old * PAGE === this.used ? m.offset : this.used;
    const end = base + size * PAGE;
    if (end > MAX_ARENA) return 0xffffffff;
    this.reserve(end);
    if (base !== m.offset)
      this.arena.copyWithin(base, m.offset, m.offset + old * PAGE);
    m.size = size;
    m.offset = base;
    return old;
  }
  access(m, ins, sp) {
    const { stack, arena } = this,
      writing = ins.op >= 54;
    if (writing) sp--;
    const offset = stack[sp - 1] + ins.arg,
      width = 1 << (ins.aux & 3);
    if (offset + width > m.size * PAGE) throw TRAP;
    const at = m.offset + offset;
    const big = wide(ins.aux >> 8);
    if (writing) {
      const x = stack[sp];
      if (width === 8) arena.writeBigUInt64LE(x, at);
      else {
        const low = big ? Number(BigInt.asUintN(32, x)) : x;
        if (width === 1) arena[at] = low;
        else if (width === 2) arena.writeUInt16LE(low & 65535, at);
        else arena.writeUInt32LE(low, at);
      }
      return sp - 1;
    }

    if (width === 8) stack[sp - 1] = arena.readBigUInt64LE(at);
    else {
      let x =
        width === 1
          ? arena[at]
          : width === 2
            ? arena.readUInt16LE(at)
            : arena.readUInt32LE(at);
      if (ins.aux & 4) {
        const shift = 32 - width * 8;
        x = (x << shift) >> shift;
      }
      stack[sp - 1] = big ? BigInt.asUintN(64, BigInt(x)) : x >>> 0;
    }
    return sp;
  }
  enter(fn, depth, sp) {
    const n = fn.sig.params.length;
    const base = sp - n,
      end = base + fn.locals.length;
    if (depth >= MAX_DEPTH || end > MAX_STACK) throw EXHAUSTED;
    let frame = this.frames[depth];
    if (!frame) this.frames[depth] = frame = { fn, base, pc: 0 };
    else {
      frame.fn = fn;
      frame.base = base;
      frame.pc = 0;
    }
    for (let i = n; i < fn.locals.length; i++)
      this.stack[base + i] = wide(fn.locals[i]) ? 0n : 0;
    return end;
  }
  execute(entry) {
    const { stack, frames } = this;
    let sp = this.enter(entry, 0, entry.sig.params.length),
      depth = 1;
    for (let fuel = 500000000; fuel > 0 && sp <= MAX_STACK; fuel--) {
      const fr = frames[depth - 1],
        fn = fr.fn,
        m = fn.owner;
      const { op, arg, aux } = fn.code[fr.pc++];
      switch (op) {
        case 0:
          throw TRAP;
        case 4:
          if (stack[--sp] === 0) fr.pc = arg;
          break;
        case 5:
          fr.pc = arg;
          break;
        case 12:
        case 13:
        case 14: {
          if (op === 13 && stack[--sp] === 0) break;
          const label =
            op === 14 ? fn.jumps[arg + Math.min(stack[--sp], aux)] : arg;
          const target = fn.labels[label];
          let height = fr.base + fn.locals.length + target.height;
          if (target.result) stack[height++] = stack[sp - 1];
          sp = height;
          fr.pc = target.pc;
          break;
        }
        case 15: {
          const t = fn.sig.result,
            bits = t ? stack[sp - 1] : 0;
          if (!--depth) return { t, bits };
          sp = fr.base;
          if (t) stack[sp++] = bits;
          break;
        }
        case 16:
        case 17: {
          let callee = arg;
          if (op === 17) {
            const index = stack[--sp];
            callee = m.table.elements[index];
            if (!callee || !sameType(callee.sig, arg)) throw TRAP;
          }
          sp = this.enter(callee, depth++, sp);
          break;
        }
        case 26:
          sp--;
          break;
        case 27:
          sp -= 2;
          if (stack[sp + 1] === 0) stack[sp - 1] = stack[sp];
          break;
        case 32:
          stack[sp++] = stack[fr.base + arg];
          break;
        case 33:
          stack[fr.base + arg] = stack[--sp];
          break;
        case 34:
          stack[fr.base + arg] = stack[sp - 1];
          break;
        case 35:
          stack[sp++] = arg.bits;
          break;
        case 36:
          arg.bits = stack[--sp];
          break;
        case 40:
        case 41:
        case 42:
        case 43:
        case 44:
        case 45:
        case 46:
        case 47:
        case 48:
        case 49:
        case 50:
        case 51:
        case 52:
        case 53:
        case 54:
        case 55:
        case 56:
        case 57:
        case 58:
        case 59:
        case 60:
        case 61:
        case 62:
          sp = this.access(m.mem, fn.code[fr.pc - 1], sp);
          break;
        case 63:
          stack[sp++] = m.mem.size;
          break;
        case 64:
          stack[sp - 1] = this.grow(m.mem, stack[sp - 1]);
          break;
        case 65:
        case 66:
        case 67:
        case 68:
          stack[sp++] = arg;
          break;
        default: {
          const rhs = aux === 2 ? stack[--sp] : 0;
          stack[sp - 1] = numeric(op, stack[sp - 1], rhs);
        }
      }
    }
    throw EXHAUSTED;
  }
}
module.exports = Store;
