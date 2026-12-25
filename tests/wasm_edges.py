"""Untimed mini-wasm boundary checks for built suite binaries (WABT 1.0.41)."""
import argparse
from collections import Counter
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workloads/subsystems/mini-wasm"))
import rebuild as mw

INPUT_SHA256 = "8cafeb5baacab06268d0d910de16fe10af54f7d45b2c34d41ce3c28e7792d264"
OUTPUT_SHA256 = "9e76c95d4e4c6e79eb5f34894c6b60e935b52f4fa6d6746d587fe60465e45c4a"
PAGE = 65536
MAX_U32 = 0xffffffff
TRAP = mw.STATUS["assert_trap"]
EXHAUSTED = mw.STATUS["assert_exhaustion"]

MODULE = """(module
  (type $good (func (result i32)))
  (memory (export "mem") 1 2)
  (table 3 funcref)
  (func $ok (result i32) i32.const 1234)
  (func $bad (result i64) i64.const 1234)
  (elem (i32.const 0) $ok $bad)
  (func (export "ind") (param i32) (result i32)
    local.get 0 call_indirect (type $good))
  (func (export "sel") (param i32) (result i32) (local i32)
    i32.const 7 local.tee 1 i32.const 3 local.get 0 select
    local.get 1 i32.mul)
  (func (export "grow") (param i32) (result i32)
    local.get 0 memory.grow)
  (func (export "div") (param i32) (result i32)
    i32.const -2147483648 local.get 0 i32.div_s)
  (func (export "round") (param i64) (result i32)
    local.get 0 f32.convert_i64_u i32.reinterpret_f32)
  (func (export "jump") (param i32) (result i32)
    block $outer (result i32)
      block $inner (result i32)
        i32.const 123 i32.const 17 local.get 0 br_table $inner $outer
      end
      i32.const 2 i32.mul
    end)
  (func (export "ov") (param i32) (result i32)
    local.get 0 i32.load offset=4294967295)
  (func $frames (export "frames") (param i32) (result i32)
    local.get 0 if (result i32)
      local.get 0 i32.const 1 i32.sub call $frames
    else
      i32.const 81
    end)
  {accessors}
)"""


def accessors():
    """Generate all 23 MVP loads and stores. Pass floats as integer bits."""
    functions, operations = [], []
    for ty, size in (("i32", 4), ("i64", 8), ("f32", 4), ("f64", 8)):
        bits = f"i{size * 8}"
        for width in (1, 2, 4, 8):
            if width > size or (ty != bits and width != size):
                continue
            suffix = str(width * 8) if width < size else ""
            store = f"{ty}.store{suffix}"
            to_float = f"{ty}.reinterpret_{bits}" if ty != bits else ""
            to_bits = f"{bits}.reinterpret_{ty}" if ty != bits else ""
            functions.append(f'(func (export "{store}") (param i32 {bits}) '
                             f'local.get 0 local.get 1 {to_float} {store} align=1)')
            for sign in (("_s", "_u") if suffix else ("",)):
                load = f"{ty}.load{suffix}{sign}"
                functions.append(f'(func (export "{load}") (param i32) (result {bits}) '
                                 f'local.get 0 {load} align=1 {to_bits})')
                operations.append((store, load, size, width, sign == "_s"))
    return "\n  ".join(functions), operations


def fixture(tmp):
    functions, operations = accessors()
    module = mw.wat(tmp, MODULE.format(accessors=functions))
    # Two live instances put a second memory immediately after the first.
    data = bytearray(b"MW1\0" + (b"\x01" + mw.blob(module)) * 2)
    output = bytearray(mw.result() * 2)
    memories = [bytearray(PAGE), bytearray(PAGE)]
    counts = Counter()

    def invoke(fn, arg, value=None, *, ty="i32", arg_ty="i32", instance=0, expect=None, status=0):
        data.extend(b"\x03" + mw.word(instance) + mw.name(fn) + mw.word(1 if value is None else 2))
        data.extend(struct.pack("<BQ", mw.TYPES[arg_ty], arg))
        if value is not None:
            data.extend(struct.pack("<BQ", mw.TYPES[ty], value))
        output.extend(mw.result(status, [] if expect is None else [{"type": ty, "value": expect}]))
        counts[status] += 1

    def snapshot():
        for instance, memory in enumerate(memories):
            data.extend(b"\x05" + mw.word(instance) + mw.name("mem"))
            output.extend(mw.blob(memory))

    for store, load, size, width, signed in operations:
        ty = f"i{size * 8}"
        mask = (1 << (size * 8)) - 1
        value = 0x89abcdefcafefeed & mask
        raw = value.to_bytes(size, "little")[:width]
        for addr in (0, 1, 3, 31, PAGE - width, PAGE - width + 1, PAGE, MAX_U32):
            if addr + width > PAGE:
                invoke(store, addr, value, ty=ty, status=TRAP)
                invoke(load, addr, status=TRAP)
            else:
                invoke(store, addr, value, ty=ty)
                memories[0][addr:addr + width] = raw
                invoke(load, addr, ty=ty, expect=int.from_bytes(raw, "little", signed=signed) & mask)

    # Adding the largest immediate offset must not wrap the effective address.
    invoke("ov", 1, status=TRAP)
    invoke("ov", MAX_U32, status=TRAP)
    invoke("i32.store", 9, 0x11223344, instance=1)
    memories[1][9:13] = bytes.fromhex("44332211")
    snapshot()
    for delta, result in ((0, 1), (MAX_U32, MAX_U32), (1, 1), (1, MAX_U32), (0, 2)):
        invoke("grow", delta, expect=result)
    memories[0].extend(bytearray(PAGE))
    snapshot()

    for condition in (0, 1, MAX_U32):
        invoke("jump", condition, expect=34 if condition == 0 else 17)
        invoke("sel", condition, expect=49 if condition else 21)
    invoke("ind", 0, expect=1234)
    for index in (1, 2, 3, MAX_U32):  # Wrong signature, empty slot, and out of bounds.
        invoke("ind", index, status=TRAP)
    invoke("div", 0, status=TRAP)
    invoke("div", MAX_U32, status=TRAP)
    invoke("div", 2, expect=0xc0000000)
    invoke("frames", 1023, expect=81)
    invoke("frames", 1024, status=EXHAUSTED)
    invoke("frames", 3, expect=81)

    # Narrowing via binary64 rounds the first value up to the midpoint.
    # The exact tie goes to the even significand, as does its upper neighbor.
    for delta in (-1, 0, 1):
        invoke("round", 0x8000018000000000 + delta, arg_ty="i64",
               expect=0x5f000001 if delta < 0 else 0x5f000002)

    if counts != {0: 159, TRAP: 92, EXHAUSTED: 1}:
        raise ValueError(f"unexpected invocation counts: {counts}")
    for label, payload, lock in (("input", data, INPUT_SHA256), ("output", output, OUTPUT_SHA256)):
        if mw.digest(payload) != lock:
            raise ValueError(f"changed mini-wasm {label}: {mw.digest(payload)}")
    return data, output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", nargs="+", type=Path, metavar="BIN")
    binaries = [exe.resolve(strict=True) for exe in parser.parse_args().binaries]
    try:
        version = subprocess.check_output(["wat2wasm", "--version"]).strip()
    except FileNotFoundError:
        parser.error("wat2wasm (WABT 1.0.41) must be on PATH")
    if version != b"1.0.41":
        parser.error(f"expected wat2wasm 1.0.41, found {version!r}")

    with tempfile.TemporaryDirectory(prefix="wasm-edges-") as scratch:
        path = Path(scratch) / "edges.mw"
        data, expected = fixture(path.parent)
        path.write_bytes(data)
        for exe in binaries:
            for mode, status, output in (("spec", 0, expected), ("run", 2, b"")):
                p = subprocess.run([exe, "mini-wasm", mode, path.name], cwd=scratch,
                                   capture_output=True, timeout=30)
                if p.returncode != status or p.stderr or p.stdout != output:
                    raise SystemExit(f"{exe} failed mini-wasm {mode}: status {p.returncode}, "
                                     f"stderr {p.stderr[:180]!r}, output {len(p.stdout)} bytes, "
                                     f"sha256 {mw.digest(p.stdout)}")
    print(f"{len(binaries)} binaries: 252 mini-wasm invocations and strict rejection passed per binary")


if __name__ == "__main__":
    main()
