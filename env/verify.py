#!/usr/bin/env python3
"""Verify the frozen Linux environment before building or timing submissions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
LOCK = HERE / "tools.lock.json"
IMAGE = Path("/opt/langbench")
DATA = IMAGE / "data"
EVENTS = ("instructions", "cycles", "branch-misses", "LLC-load-misses")
TOOLS = ("clang", "clang++", "ld.lld", "rustc", "cargo", "zig", "blood", "wrk",
         "python3", "taskset", "jq", "gzip", "perf", "objdump", "size", "strip", "ldd")
LIB = Path("/usr/lib/x86_64-linux-gnu")
GIB = 1 << 30


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def recipe_digest():
    contents = {}
    sources = {
        "env/Dockerfile": "env/Dockerfile",
        "env/install-tools.sh": "install-tools.sh",
        "env/tools.lock.json": "env/tools.lock.json",
        "harness/datasets.lock.json": "harness/datasets.lock.json",
        "workloads/atomic/http/rust/Cargo.lock": "http/Cargo.lock",
    }
    for source, installed in sources.items():
        contents[source] = sha256(HERE.parent / source)
        if contents[source] != sha256(IMAGE / installed):
            raise RuntimeError(f"image inputs differ from checkout: {source}")
    return hashlib.sha256(json.dumps(contents, sort_keys=True).encode()).hexdigest()


def fingerprint():
    records = {}
    for name in TOOLS:
        path = shutil.which(name)
        if not path:
            raise RuntimeError(f"missing executable: {name}")
        option = {"rustc": "-vV", "zig": "version"}.get(name, "--version")
        result = subprocess.run([path, option], text=True, capture_output=True, timeout=20)
        # wrk prints its version, then complains about the missing benchmark URL.
        output = result.stdout.strip().splitlines()
        if name == "wrk":
            output = [line for line in output if line.startswith("wrk ")]
        elif result.returncode:
            raise RuntimeError(f"{name} {option}: {result.stderr}")
        if not output:
            raise RuntimeError(f"no version from {name}")
        version = "\n".join(output) if name == "rustc" else output[0]
        records[name] = {"sha256": sha256(path), "version": version}
    for name in ("libz.so.1", "libc.so.6", "libLLVM.so.21.1", "libclang-cpp.so.21.1"):
        records[name] = {"sha256": sha256(LIB / name)}
    records["blood-std"] = {"sha256": sha256("/opt/blood/std-store/sysroot.k2")}
    records["rust-deps"] = {"sha256": sha256("/opt/langbench/http/Cargo.lock")}
    return records


def resources(dev=False):
    release = platform.freedesktop_os_release()
    if (platform.machine(), release["ID"], release["VERSION_ID"]) != ("x86_64", "ubuntu", "24.04"):
        raise RuntimeError("expected x86_64 Ubuntu 24.04")
    affinity = sorted(os.sched_getaffinity(0))
    nproc = int(subprocess.check_output(["nproc"]))
    mem = int(Path("/proc/meminfo").read_text().splitlines()[0].split()[1]) * 1024
    cgroup = Path("/sys/fs/cgroup")
    if (cgroup / "memory.max").exists():
        limit = (cgroup / "memory.max").read_text().strip()
        if limit != "max":
            mem = min(mem, int(limit))
    quota = nproc
    if (cgroup / "cpu.max").exists():
        cpu, period = (cgroup / "cpu.max").read_text().split()
        if cpu != "max":
            quota = min(nproc, int(cpu) / int(period))
    disk = shutil.disk_usage(".")
    cpuinfo = Path("/proc/cpuinfo").read_text().splitlines()
    flags = set.intersection(*(set(line.split(":")[1].split()) for line in cpuinfo
                               if line.startswith("flags")))
    models = sorted({line.split(":", 1)[1].strip() for line in cpuinfo
                     if line.startswith("model name")})
    required = set("cx16 lahf_lm popcnt sse4_1 sse4_2 ssse3 avx avx2 bmi1 bmi2 f16c fma movbe xsave".split())
    if not (flags & {"abm", "lzcnt"}):
        required.add("lzcnt")
    if missing := required - flags:
        raise RuntimeError(f"x86-64-v3 features missing: {sorted(missing)}")
    result = dict(os=release["PRETTY_NAME"], machine=platform.machine(), nproc=nproc,
                  kernel=platform.release().split("-")[0], cpu_models=models,
                  common_features=sorted(flags), page_bytes=os.sysconf("SC_PAGE_SIZE"),
                  affinity=affinity, cpu_quota=quota, memory_bytes=mem,
                  disk_bytes=disk.total, free_bytes=disk.free, x86_64_v3=True)
    if dev:
        if quota < 1 or not affinity or mem < GIB or disk.free < GIB:
            raise RuntimeError(f"insufficient dev resources: {result}")
    else:
        # Allow kernel-reserved memory and filesystem metadata on a 16/64 GiB guest.
        if (quota < 8 or not set(range(8)).issubset(affinity)
                or mem < 15 * GIB or disk.total < 60 * GIB or disk.free < 8 * GIB):
            raise RuntimeError(f"insufficient resources: {result}")
    return result


def perf_probe():
    cmd = ["perf", "stat", "-x,", "-e", ",".join(EVENTS), "--", "true"]
    test = subprocess.run(cmd, text=True, capture_output=True, timeout=15,
                          env={**os.environ, "LC_ALL": "C"})
    # perf can implicitly restrict events to userspace and append ":u".
    counted = {fields[2].split(":")[0] for line in test.stderr.splitlines()
               if len(fields := line.split(",")) > 2 and fields[0].isdigit()}
    ok = test.returncode == 0 and counted.issuperset(EVENTS)
    return {"available": ok, "events": list(EVENTS), "exit": test.returncode,
            "supported": sorted(counted.intersection(EVENTS)),
            "diagnostic": "" if ok else test.stderr.strip()[:500]}


def runtime_fingerprint():
    lock = HERE / "runtimes.lock.json"
    records = {}
    for package in json.loads(lock.read_text()).values():
        for rel, expected in package["binaries"].items():
            path = IMAGE / "runtimes" / rel
            if not path.exists() or sha256(path) != expected:
                raise RuntimeError(f"missing or changed {rel}; rebuild the full image with ./bench image build")
            records[rel] = {"sha256": expected}
            if path.parent.name == "bin":
                if shutil.which(path.name) != str(path):
                    raise RuntimeError(f"expected {path} on PATH")
                flag = "version" if path.name == "go" else "--version"
                records[rel]["version"] = subprocess.check_output([path, flag], text=True).splitlines()[0]
    return dict(runtime_lock_sha256=sha256(lock), runtimes=records)


def verify(tools_only=False, dev=False, runtimes=False):
    expected = json.loads(LOCK.read_text())
    actual = fingerprint()
    changed = sorted(k for k in actual.keys() | expected.keys() if actual.get(k) != expected.get(k))
    if changed:
        raise RuntimeError(f"toolchain drift: {changed}")
    result = {"resources": resources(dev=dev), "tools": actual, "perf": perf_probe(),
              "tool_lock_sha256": sha256(LOCK),
              "network_policy": os.environ.get("LANGBENCH_NETWORK", "unspecified")}
    if dev:
        result["mode"] = "dev"
    if runtimes:
        result.update(runtime_fingerprint())
    if not tools_only:
        result["image_recipe_sha256"] = recipe_digest()
        sys.path.insert(0, str(HERE.parent))
        from harness.datasets import verify as check_data
        result["inputs"] = check_data(DATA)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--tools-only", action="store_true")
    mode.add_argument("--capture", action="store_true", help="emit candidate hashes, without verification")
    parser.add_argument("--dev", action="store_true",
                        help="relax 8-CPU / 16 GiB / 64 GiB production minimums for local dev or CI")
    parser.add_argument("--runtimes", action="store_true")
    args = parser.parse_args()
    print(json.dumps(fingerprint() if args.capture else verify(args.tools_only, dev=args.dev, runtimes=args.runtimes),
                     indent=2, sort_keys=True))
