"""Compare the runtime matrix with the published, untimed native event streams."""
import argparse
from collections import Counter
import csv
import hashlib
import io
import os
from pathlib import Path
import platform
import runpy
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REVISION = "c9513a71778aa9937282054a6cb81cf96e490c07"
WASM = "workloads/subsystems/mini-wasm"
BTREE = "workloads/atomic/btree"
NATIVE = "results/diagnostics/paired-v2/traces"
MVP = {*range(6), *range(11, 18), 26, 27, *range(32, 37), *range(40, 192)}


def export(tmp):
    paths = [WASM, BTREE, NATIVE, "harness",
             "results/diagnostics/implementation/wasm-opcodes.csv",
             "results/diagnostics/implementation/btree-structure.csv"]
    data = subprocess.check_output(["git", "archive", REVISION, *paths], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        archive.extractall(tmp, filter="data")
    sys.path.insert(0, str(tmp))
    return runpy.run_path(str(tmp / NATIVE / "replay.py"))


def builds(tmp, source, patch):
    from harness.build import application
    from harness.plugins import runtimes

    subprocess.run(["git", "apply", "--directory=" + source, HERE / patch], check=True, cwd=tmp)
    slug = Path(source).name
    binaries = {}
    for name in runtimes.VARIANTS:
        work = tmp / slug / name
        work.mkdir(parents=True)
        plan = runtimes.prepare(work, {slug: tmp / source}, name)
        env = {**os.environ, **plan.get("env", {})}
        if name == "go" and platform.machine() not in ("x86_64", "AMD64"):
            env.pop("GOAMD64")
        for command in plan["clean"]:
            subprocess.run(command, cwd=work, env=env, check=True, timeout=180)
        binaries[name] = application(work, work / plan["binary"], plan)
    return binaries


def wasm(tmp, binaries, native):
    ref = native["LOCK"]["wasm"]
    runpy.run_path(str(tmp / WASM / "bench.py"))["prepare"](tmp)
    common = None
    for name, exe in binaries.items():
        for mode, case in [("spec", "spec"), ("run", "coremark")]:
            expected = (tmp / f"{case}.expected").read_bytes()
            extra = native["run"](exe, "mini-wasm", mode, tmp / f"{case}.mw", expected)
            seen = {i for i, flag in enumerate(extra[:256]) if flag}
            stream = extra[256:]
            if mode == "spec":
                if seen != MVP or stream:
                    raise ValueError(f"{name}: expected all 172 MVP opcodes at decode")
                continue
            if len(stream) != ref["event_bytes"] or hashlib.sha256(stream).hexdigest() != ref["events_sha256"]:
                raise ValueError(f"{name}: CoreMark event hash differs from the native trace")
            if common is None:
                common = stream
            elif stream != common:
                raise ValueError(f"{name}: CoreMark event stream differs from Go")
    with (tmp / native["PREVIOUS"] / "wasm-opcodes.csv").open() as f:
        counts = {int(r["opcode_hex"], 16): int(r["events"]) for r in csv.DictReader(f)}
    if Counter(common[::8]) != counts:
        raise ValueError("CoreMark opcode counts differ")
    print(f"Wasm: {len(binaries)} builds, {len(MVP)} decoded MVP opcodes, "
          f"{len(common)//8:,} matching CoreMark events.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workload", nargs="?", choices=("mini-wasm", "btree"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="runtime-traces-") as directory:
        tmp = Path(directory)
        native = export(tmp)
        if args.workload != "btree":
            wasm(tmp, builds(tmp, WASM, "wasm-trace.patch"), native)
        if args.workload != "mini-wasm":
            native["btree"](tmp, builds(tmp, BTREE, "btree-trace.patch"))


if __name__ == "__main__":
    main()
