"""Rebuild and compare untimed CoreMark and B+ tree traces in a temporary Git export."""
import argparse
from collections import Counter
import csv
from hashlib import file_digest, sha256
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
LOCK = json.loads((HERE / "trace-summary.json").read_bytes())
WASM = "workloads/subsystems/mini-wasm"
BTREE = "workloads/atomic/btree"
PREVIOUS = "results/diagnostics/implementation"


def digest(blob):
    return sha256(blob).hexdigest()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def prepare(repo, tmp):
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args])

    rev = LOCK["revision"]
    for path, tree in LOCK["git_trees"].items():
        check(git("rev-parse", rev + ":" + path).decode().strip() == tree, path)
    export = git("archive", rev, WASM, BTREE, "harness/plugins", PREVIOUS + "/btree-structure.csv",
                 PREVIOUS + "/wasm-opcodes.csv")
    with tarfile.open(fileobj=io.BytesIO(export)) as archive:
        archive.extractall(tmp, filter="data")
    for name, expected in LOCK["files_sha256"].items():
        path = (HERE if name.endswith(".patch") else tmp / PREVIOUS) / name
        check(digest(path.read_bytes()) == expected, name)
    for source, patch in [(WASM, "wasm-trace.patch"), (BTREE, "btree-trace.patch")]:
        subprocess.run(["git", "apply", "--directory=" + source, HERE / patch], cwd=tmp, check=True)


def builds(tmp, source, tools):
    root = tmp / source
    cpp = [tools["clang++"], "-std=c++20", "-O2"]
    rust = [tools["rustc"], "--edition=2021"]
    if source == WASM:
        cpp.append("-ffp-contract=off")
        rust.append("-O")
    else:
        rust += ["-Copt-level=2", "-Cpanic=abort"]
    cpp += ["-fno-math-errno", "-fno-exceptions", "-fno-rtti", "driver.cpp"]
    cpp.extend(sorted((root / "cpp").glob("*.cpp")))
    zig = [tools["zig"], "build-exe", "main.zig", "-lc", "-fstrip", "-O"]
    plans = {"cpp": cpp + ["-o", "bench"], "rust": rust + ["main.rs", "-o", "bench"],
             "blood": [tools["blood"], "build", "--release", "-o", "./bench"],
             "zig-safe": zig + ["ReleaseSafe", "-femit-bin=bench-safe"],
             "zig-fast": zig + ["ReleaseFast", "-femit-bin=bench-fast"]}
    result = {}
    for variant, cmd in plans.items():
        print("Compiling", root.name, variant, flush=True)
        language = variant.split("-")[0]
        work = tmp / root.name / language
        if not work.exists():
            work.mkdir(parents=True)
            generate = runpy.run_path(str(tmp / "harness/plugins" / (language + ".py")))["prepare"]
            generate(work, {root.name: root}, variant)
        subprocess.run(cmd, cwd=work, check=True, timeout=300)
        result[variant] = work / cmd[-1].split("=")[-1]
    check(sorted(result) == LOCK["compared_builds"], "variant set")
    return result


def run(exe, slug, mode, path, expected):
    p = subprocess.run([exe, slug, mode, path.name], cwd=path.parent, capture_output=True, timeout=120)
    check(p.returncode == 0 and not p.stderr and p.stdout.startswith(expected),
          f"{exe} {mode} {path.name}: exit={p.returncode}, stderr={p.stderr[:160]!r}, output mismatch")
    return memoryview(p.stdout)[len(expected):]


def wasm(tmp, binaries):
    ref = LOCK["wasm"]
    runpy.run_path(str(tmp / WASM / "bench.py"))["prepare"](tmp)
    path = tmp / "coremark.mw"
    expected = (tmp / "coremark.expected").read_bytes()
    check(digest(path.read_bytes()) == ref["input_sha256"] and digest(expected) == ref["output_sha256"],
          "CoreMark input or output")
    common = None
    for name, exe in binaries.items():
        data = run(exe, "mini-wasm", "run", path, expected)
        magic, rolling, n = struct.unpack_from("<8sQQ", data)
        stream = data[24:]
        check(magic == b"MWTRACE1" and f"{rolling:016x}" == ref["native_hash64"], name + " trace header")
        check(n == ref["events"] and len(stream) == 8*n, name + " trace length")
        if common is None:
            common = stream
            check(digest(common) == ref["events_sha256"], "CoreMark digest")
        else:
            check(common == stream, name + " CoreMark event mismatch")
    counts, checkpoints = Counter(), []
    h = 0
    step = ref["checkpoint_events"] * 8
    for pos in range(0, len(common), step):
        chunk = common[pos:pos+step]
        for (event,) in struct.iter_unpack("<Q", chunk):
            op, pc = event & 255, (event >> 8) & 0xffffff
            slots, depth = (event >> 32) & 0xfffff, event >> 52
            counts[op] += 1
            h = (h * 1000003 + op + 257 * pc + (slots << 32) + (depth << 40)) % (1 << 64)
        checkpoints.append([(pos + len(chunk)) // 8, f"{h:016x}", digest(chunk)])
    with (tmp / PREVIOUS / "wasm-opcodes.csv").open() as f:
        check(counts == {int(r["opcode_hex"], 16): int(r["events"]) for r in csv.DictReader(f)}, "opcode counts")
    check(digest(json.dumps(checkpoints, separators=(",", ":")).encode()) == ref["checkpoint_array_sha256"],
          "CoreMark checkpoints")
    print(f"CoreMark: {len(binaries)} builds, {n:,} events, {len(checkpoints)} checkpoints matched.", flush=True)


def btree(tmp, binaries):
    ref = LOCK["btree"]
    sys.path.insert(0, str(tmp / BTREE))
    import bench
    import verify

    with (tmp / PREVIOUS / "btree-structure.csv").open() as f:
        rows = {r["input_sha256"]: r for r in csv.DictReader(f)}
    total = invocations = 0
    collapse = bench._trace(8192, bench.SEED, collapse=True)
    for raw in [collapse, *verify.traces()]:
        row = rows.pop(digest(raw))
        expected = bench._reference(raw)
        check(digest(expected) == row["oracle_sha256"], row["case"] + " oracle")
        path = tmp / (row["case"] + ".bin")
        path.write_bytes(raw)
        common = None
        for name, exe in binaries.items():
            for mode in ref["key_modes"]:
                stream = run(exe, "btree", mode, path, expected)
                invocations += 1
                if common is None:
                    common = stream
                    check(digest(stream) == row["events_sha256"], row["case"] + " trace digest")
                else:
                    check(stream == common, f"{row['case']} {name} {mode} event mismatch")
        counts = Counter(tag for tag, value in struct.iter_unpack("<QQ", common))
        check(len(common) == 16 * int(row["events"]), row["case"] + " length")
        total += len(common) // 16
        for tag, column in enumerate(list(row)[5:], 1):
            check(counts[tag] == int(row[column]), row["case"] + " " + column)
    check(not rows and invocations == ref["invocations"] and total == ref["common_events"], "B+ tree totals")
    print(f"B+ tree: {invocations} invocations, {total:,} events across all inputs matched.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    args = parser.parse_args()
    tools = {}
    for name, info in LOCK["toolchains"].items():
        path = shutil.which(name)
        if not path:
            parser.error(f"missing {name} on PATH")
        exe = Path(path).absolute()
        with exe.open("rb") as f:
            check(file_digest(f, "sha256").hexdigest() == info["sha256"], f"expected {info['version']}")
        tools[name] = exe
    with tempfile.TemporaryDirectory(dir=Path.cwd(), prefix="replay-") as folder:
        tmp = Path(folder)
        os.environ.update(TMPDIR=folder, XDG_CACHE_HOME=str(tmp / "cache"), BLOOD_CC=str(tools["clang"]),
                          ZIG_LOCAL_CACHE_DIR=str(tmp / "local"), ZIG_GLOBAL_CACHE_DIR=str(tmp / "global"),
                          CLANG_MODULE_CACHE_PATH=str(tmp / "modules"))
        prepare(args.repo.resolve(), tmp)
        wasm(tmp, builds(tmp, WASM, tools))
        btree(tmp, builds(tmp, BTREE, tools))


if __name__ == "__main__":
    main()
