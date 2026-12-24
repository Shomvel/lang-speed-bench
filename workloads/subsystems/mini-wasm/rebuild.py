"""Rebuild the frozen, independently scored binary scripts (WABT 1.0.41 + Node 22)."""
import collections
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import subprocess
import tarfile
import tempfile
import urllib.request
import zlib

HERE = Path(__file__).resolve().parent
SPEC = "977f97014c962f7bd1291fcc6d28b41a924882bf"  # WebAssembly/spec wg-1.0
WASM3 = "7b1a9756b31f73cbe39440b9c0ad4484b0f0b536"  # MVP build (before bulk memory)
FEATURES = ["--disable-" + f for f in ("simd", "multi-value", "reference-types",
                                        "saturating-float-to-int", "sign-extension", "bulk-memory")]
TYPES = {"i32": 127, "i64": 126, "f32": 125, "f64": 124}
STATUS = {"module": 0, "assert_invalid": 1, "assert_malformed": 1,
          "assert_unlinkable": 2, "assert_uninstantiable": 3,
          "assert_return": 0, "action": 0, "assert_trap": 3, "assert_exhaustion": 4}
SPECTEST = """(module
  (func (export "print"))
  (func (export "print_i32") (param i32))
  (func (export "print_i64") (param i64))
  (func (export "print_f32") (param f32))
  (func (export "print_f64") (param f64))
  (func (export "print_i32_f32") (param i32 f32))
  (func (export "print_f64_f64") (param f64 f64))
  (global (export "global_i32") i32 (i32.const 666))
  (global (export "global_i64") i64 (i64.const 666))
  (global (export "global_f32") f32 (f32.const 666.6))
  (global (export "global_f64") f64 (f64.const 666.6))
  (memory (export "memory") 1 2)
  (table (export "table") 10 20 funcref))
"""
CLOCK = """(module
  (global $tick (mut i64) (i64.const 0))
  (func (export "clock_ms") (result i64)
    global.get $tick
    global.get $tick i64.const 25000 i64.add global.set $tick))
"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fetch(url, lock):
    with urllib.request.urlopen(url, timeout=120) as response:
        data = response.read()
    if digest(data) != lock:
        raise ValueError("changed upstream artifact: " + url)
    return data


def wat(tmp, src):
    path = tmp / "host.wat"
    path.write_text(src)
    subprocess.run(["wat2wasm", *FEATURES, path, "-o", tmp / "host.wasm"], check=True)
    return (tmp / "host.wasm").read_bytes()


def word(n):
    return struct.pack("<I", n)


def blob(data):
    return word(len(data)) + data


def name(text):
    return blob(text.encode())


def result(status=0, expected=()):
    if len(expected) > 1:
        raise ValueError("multi-value result in MVP")
    if not expected or status:
        return struct.pack("<BBQ", status, 0, 0)
    ty = TYPES[expected[0]["type"]]
    value = expected[0]["value"]
    if value in ("nan:canonical", "nan:arithmetic"):
        value = 0x7FC00000 if ty == 125 else 0x7FF8000000000000
    return struct.pack("<BBQ", 0, ty, int(value))


def convert_nans(stem, text):
    # WABT now expects the result type on both NaN assertion forms.
    def normalize(m):
        kind, action, method = m.groups()
        ty = stem if stem in ("f32", "f64") else method.split(".")[0]
        if method == "no_fold_promote_demote":
            ty = "f32"
        if ty not in ("f32", "f64"):
            raise ValueError(method)
        return f"(assert_return {action} ({ty}.const nan:{kind}))"

    return re.sub(r'^\(assert_return_(arithmetic|canonical)_nan (\(invoke "([^"]+)".*\))\)$',
                  normalize, text, flags=re.M)


def script(tmp, src, host, script_bytes, answer, counts, lines):
    src.write_text(convert_nans(src.stem, src.read_text()))
    target = tmp / "script.json"
    subprocess.run(["wast2json", *FEATURES, src, "-o", target], check=True)
    commands = json.loads(target.read_bytes())["commands"]
    if not any(cmd.get("module_type") != "text" for cmd in commands):
        counts["text_only_scripts"] += 1
    script_bytes += b"\x00\x01" + blob(host) + b"\x02" + word(0) + name("spectest")
    lines.append(f"{src.name}: host")
    answer += result()
    modules = {None: 0}
    serial = 0
    for cmd in commands:
        kind = cmd["type"]
        if cmd.get("module_type") == "text":
            if kind != "assert_malformed":
                raise ValueError(cmd)
            counts["text_malformed_excluded"] += 1
            continue
        counts[kind] += 1
        if kind == "register":
            script_bytes += b"\x02" + word(modules[cmd.get("name")]) + name(cmd["as"])
            continue
        lines.append(f"{src.name}:{cmd['line']} {kind} {cmd.get('text', '')}")
        if "filename" in cmd:
            serial += 1
            module = (tmp / cmd["filename"]).read_bytes()
            script_bytes += b"\x01" + blob(module)
            if kind == "module":
                modules[None] = modules[cmd.get("name")] = serial
        else:
            act = cmd["action"]
            opcode = 4 if act["type"] == "get" else 6 if kind == "action" else 3
            script_bytes.append(opcode)
            script_bytes += word(modules[act.get("module")]) + name(act["field"])
            if opcode != 4:
                script_bytes += word(len(act["args"]))
                for arg in act["args"]:
                    script_bytes += struct.pack("<BQ", TYPES[arg["type"]], int(arg["value"]))
        answer += result(STATUS[kind], cmd.get("expected", []) if kind != "action" else [])


def spec(tmp, archive, line_path=None):
    host = wat(tmp, SPECTEST)
    data = bytearray(b"MW1\0")
    answer = bytearray()
    counts = collections.Counter()
    lines = []
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in sorted(tar.getmembers(), key=lambda m: m.name):
            if not re.fullmatch(r"spec-[a-f0-9]+/test/core/[^/]+\.wast", member.name):
                continue
            counts["scripts"] += 1
            src = tmp / Path(member.name).name
            src.write_bytes(tar.extractfile(member).read())
            script(tmp, src, host, data, answer, counts, lines)
    if line_path:
        line_path.write_text("\n".join(lines) + "\n")
    return data, answer, dict(sorted(counts.items()))


def coremark(tmp, wasm):
    path = tmp / "coremark.wasm"
    path.write_bytes(wasm)
    subprocess.run(["wasm-validate", *FEATURES, path], check=True)
    clock = wat(tmp, CLOCK)
    data = (b"MW1\0\x01" + blob(clock) + b"\x02" + word(0) + name("env")
            + b"\x01" + blob(wasm) + b"\x03" + word(1) + name("run") + word(0)
            + b"\x05" + word(1) + name("memory"))
    js = """
    const mod = new WebAssembly.Module(require("fs").readFileSync(process.argv[1]));
    let t = 0n;
    const {run, memory} = new WebAssembly.Instance(mod, {
        env: {clock_ms: () => { const now = t; t += 25000n; return now; }}
    }).exports;
    const result = Buffer.alloc(14);
    result[1] = 125;
    result.writeFloatLE(run(), 2);
    result.writeUInt32LE(memory.buffer.byteLength, 10);
    process.stdout.write(Buffer.concat([result, new Uint8Array(memory.buffer)]));
    """
    observed = subprocess.check_output(["node", "-e", js, path])
    return data, result() * 2 + observed, {"wasm_sha256": digest(wasm)}


def rebuild():
    if subprocess.check_output(["wast2json", "--version"]).strip() != b"1.0.41":
        raise RuntimeError("use WABT 1.0.41")
    archive = fetch(f"https://codeload.github.com/WebAssembly/spec/tar.gz/{SPEC}",
                    "492f9a90dda9536d687746185f329c96a35226e5386ff82b331098d9070179a2")
    wasm = fetch(f"https://raw.githubusercontent.com/wasm3/wasm3/{WASM3}/"
                 "test/wasi/coremark/coremark-minimal.wasm",
                 "77da1d88a16d432a6c74d3e60d1e239003f2adc1e50b31125507bb8e175af05a")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        for key, (data, answer, meta) in [("spec", spec(tmp, archive)),
                                           ("coremark", coremark(tmp, wasm))]:
            print(key, digest(data), digest(answer), meta)
            for ext, payload in [("mw", data), ("expected", answer)]:
                (HERE / f"{key}.{ext}.z").write_bytes(zlib.compress(payload, 9))


if __name__ == "__main__":
    rebuild()
