"use strict";
const {
  Reader,
  check,
  wide,
  PAGE,
  INVALID,
  EXHAUSTED,
} = require("./binary.cjs");
const Module = require("./loader.cjs");
const Store = require("./machine.cjs");

// Only failures within module loading and invocation are script results.
// Envelope errors always reject the file.
function status(e) {
  if (!Number.isInteger(e) || e < INVALID || e > EXHAUSTED) throw e;
  return e;
}
function script(mode, data) {
  const r = new Reader(data),
    s = new Store();
  check((mode === "run" || mode === "spec") && r.word() === 0x31574d);
  let output = Buffer.alloc(4096),
    length = 0;
  function reserve(n) {
    if (length + n > output.length) {
      const next = Buffer.alloc(Math.max(length + n, output.length * 2));
      next.set(output.subarray(0, length));
      output = next;
    }
  }
  while (r.remaining) {
    const tag = r.next();
    let code = 0,
      t = 0,
      bits = 0;
    if (tag === 0) {
      s.reset();
      continue;
    }
    if (tag === 1) {
      const part = new Reader(r.take(r.word()));
      try {
        s.modules.push(new Module(s).load(part));
      } catch (e) {
        code = status(e);
        s.modules.push(new Map());
      }
    } else {
      const id = r.word();
      check(id < s.modules.length);
      const key = r.name(r.word());
      if (tag === 2) {
        s.names.set(key, s.modules[id]);
        continue;
      }
      const item = s.modules[id].get(key);
      check(item);
      const { kind, target } = item;
      if ((tag === 3 || tag === 6) && kind === 0) {
        const { params } = target.sig;
        check(r.word() === params.length);
        for (let i = 0; i < params.length; i++) {
          const ty = r.next(),
            arg = r.bits();
          check(ty === params[i] && (wide(ty) || arg <= 0xffffffffn));
          s.stack[i] = wide(ty) ? arg : Number(arg);
        }
        try {
          const result = s.execute(target);
          if (tag === 3) {
            t = result.t;
            bits = result.bits;
          }
        } catch (e) {
          code = status(e);
        }
      } else if (tag === 4 && kind === 3) {
        t = target.t;
        bits = target.bits;
      } else if (tag === 5 && kind === 2) {
        const n = target.size * PAGE;
        reserve(4 + n);
        output.writeUInt32LE(n, length);
        output.set(
          s.arena.subarray(target.offset, target.offset + n),
          length + 4,
        );
        length += 4 + n;
        continue;
      } else throw INVALID;
    }
    check(mode === "spec" || code === 0);
    reserve(10);
    output[length] = code;
    output[length + 1] = t;
    output.writeBigUInt64LE(BigInt(bits), length + 2);
    length += 10;
  }
  return output.subarray(0, length);
}

module.exports = function run(mode, data) {
  try {
    return script(mode, data);
  } catch (e) {
    throw new RangeError("invalid Wasm script: " + status(e));
  }
};
