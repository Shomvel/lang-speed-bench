"""Compiler adapters, cold/rebuild receipts and disassembly evidence."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import time

from harness.build_contract import ALLOCATOR
from harness.runtime_contract import RUNTIMES

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def plugins(*, runtimes=False):
    result = {}
    for file in sorted((HERE / "plugins").glob("*.py")):
        loader = module(file)
        for name, safety in loader.VARIANTS.items():
            if not runtimes and name in RUNTIMES:
                continue
            if name in result:
                raise ValueError(f"duplicate build id: {name}")
            result[name] = loader, safety
    return result


def run(commands, cwd, env, compile_jobs=1):
    def execute(cmd):
        subprocess.run(cmd, cwd=cwd, env=env, check=True, timeout=1200)

    start = time.monotonic_ns()
    if compile_jobs > 1:
        # Only the independent translation units may overlap. Propagate a
        # compile failure before attempting to link a partial application.
        with ThreadPoolExecutor(max_workers=compile_jobs) as pool:
            list(pool.map(execute, commands[:-1]))
        execute(commands[-1])
    else:
        for cmd in commands:
            execute(cmd)
    return (time.monotonic_ns() - start) / 1e9


def inspect(binary, *, static=False):
    deps = "" if static else subprocess.check_output(["ldd", binary], text=True)
    if static and "(NEEDED)" in subprocess.check_output(["readelf", "-d", binary], text=True):
        raise ValueError("expected a statically linked Go executable")
    if not static and ("libc.so.6" not in deps or re.search(
        r"not found|lib(z|deflate|yyjson|simdjson|uv|mimalloc|jemalloc|jq|json-c|sqlite3|zstd)\.", deps
    )):
        raise ValueError(f"unexpected dependency in {binary.name}: {deps}")
    size = subprocess.check_output(["size", "-A", binary], text=True)
    sections = {fields[0]: int(fields[1]) for line in size.splitlines()
                if (fields := line.split()) and fields[0].startswith(".") and len(fields) == 3}
    text = sections[".text"]
    debug = sum(n for k, n in sections.items() if k.startswith((".debug_", ".zdebug_")))
    stripped = binary.with_suffix(".stripped")
    subprocess.run(["strip", "-o", stripped, binary], check=True)
    imports = "" if static else subprocess.check_output(["nm", "-D", "--undefined-only", binary], text=True)
    allocator = sorted({fields[-1] for line in imports.splitlines()
                        if (fields := line.split()) and ALLOCATOR.fullmatch(fields[-1])})
    return dict(bytes=binary.stat().st_size, stripped_bytes=stripped.stat().st_size, text_bytes=text,
                debug_bytes=debug,
                sha256=digest(binary), ldd=deps.splitlines(), allocator_imports=allocator)


def instruction_counts(lines):
    """Count disassembly rows by emitted block, not by demangled name."""
    symbols = []
    counts = Counter()
    total = 0
    for line in lines:
        match = re.match(r"^([0-9a-f]+) <(.+)>:", line)
        if match:
            address, name = match.groups()
            symbols.append((address, name, total))
            counts[name] += 1
        elif re.match(r"^\s+[0-9a-f]+:\s+\S", line):
            total += 1
    names = {}
    for i, (address, name, start) in enumerate(symbols):
        end = symbols[i + 1][2] if i + 1 < len(symbols) else total
        key = name if counts[name] == 1 else f"{name} @0x{address}"
        if key in names:
            raise ValueError(f"ambiguous disassembly block: {key}")
        names[key] = end - start
    return total, names


def disassembly(binary, workloads, *, go=False):
    """Count instructions per *emitted symbol*. Never present these as dynamic counts."""
    with subprocess.Popen(["objdump", "-dC", "--no-show-raw-insn", binary],
                          text=True, errors="replace", stdout=subprocess.PIPE) as p:
        total, names = instruction_counts(p.stdout)
        if p.wait():
            raise RuntimeError(f"objdump failed for {binary.name}")
    ranked = sorted(names, key=names.get, reverse=True)
    matches = {}
    for slug, hints in workloads.items():
        if go:
            # Filter on the Go package, including methods and generic instantiations.
            hints = [f"bench/{slug}."]
        selected = [s for s in ranked
                    if not any(x in s for x in ("miniz_oxide", "std.compress", "compress.flate",
                                               "compress.zlib.", "std::io", "core::ptr::drop_in_place",
                                               "array_list.ArrayListAligned"))
                    and any(h.lower() in s.lower() for h in hints)]
        matches[slug] = {s: names[s] for s in selected[:8]}
    return dict(instructions=total, by_workload=matches,
                largest_symbols={s: names[s] for s in ranked[:12]})


def application(work, product, plan):
    """Use exec so wait4, live HTTP PIDs and affinity include the actual JVM."""
    if "runner" not in plan:
        return product
    wrapper = work / (product.name + ".sh")
    command = shlex.join([*plan["runner"], str(product)])
    wrapper.write_text(f'#!/bin/sh\nexec {command} "$@"\n')
    wrapper.chmod(0o755)
    return wrapper


def payload(name, product):
    """Source, bytecode and a bundled JS engine have no comparable application .text."""
    if name in ("go", "cpp", "rust", "blood", "zig-safe", "zig-fast"):
        return inspect(product, static=name == "go")
    result = dict(bytes=product.stat().st_size, sha256=digest(product),
                  stripped_bytes=None, text_bytes=None)
    if name in ("js", "js-bun"):
        files = {str(p.relative_to(product.parent)): digest(p)
                 for p in sorted(product.parent.glob("*/*.cjs"))}
        result["modules"] = files
        result["bytes"] += sum((product.parent / f).stat().st_size for f in files)
    elif name == "js-bun-aot":
        result["ldd"] = subprocess.check_output(["ldd", product], text=True).splitlines()
    return result


def build_all(out, workloads, hot, *, selected=None, dev=False):
    bins, receipts = {}, {}
    js_inputs = None
    out.mkdir()
    available = plugins(runtimes=bool(set(selected or ()) & RUNTIMES.keys()))
    if selected is not None:
        unknown = [n for n in selected if n not in available]
        if unknown:
            raise ValueError(f"unknown build variants: {', '.join(unknown)}")
        items = [(name, available[name]) for name in available if name in selected]
    else:
        items = list(available.items())
    for name, (plugin, safety) in items:
        print(f"Building {name} [{safety}]", flush=True)
        work = out / name
        work.mkdir()
        plan = plugin.prepare(work, workloads, name)
        if name in ("js", "js-bun", "js-bun-aot"):
            # Include the standalone compiler's input before bundling, outside the build clock.
            staged = {p.relative_to(work): digest(p) for p in work.rglob("*.cjs")}
            if js_inputs is not None and js_inputs != staged:
                raise ValueError(f"JavaScript inputs differ for {name}")
            js_inputs = staged
        env = {**os.environ, **plan.get("env", {}), "LC_ALL": "C"}
        if name == "go":
            env["GOCACHE"] = str(work / "cache")
        clean = run(plan["clean"], work, env, plan.get("compile_jobs", 1)) if plan["clean"] else None
        product = work / plan["binary"]
        saved = work / (name + (product.suffix or ".elf"))
        shutil.copy2(product, saved)
        binary = application(work, saved, plan)
        if subprocess.check_output([binary, "--build-id"]) != b"driver-v1\n":
            raise ValueError(f"{name} did not compile the clean driver")
        incremental = None if not plan["incremental"] else 0.0
        if not dev and plan["incremental"]:
            edit = work / plan["edit"]
            original = edit.read_bytes()
            if original.count(b"driver-v1") != 1:
                raise ValueError(f"missing incremental change marker in {edit}")
            edit.write_bytes(original.replace(b"driver-v1", b"driver-v2"))
            try:
                incremental = run(plan["incremental"], work, env)
                if subprocess.check_output([application(work, product, plan), "--build-id"]) != b"driver-v2\n":
                    raise ValueError(f"{name} did not rebuild the edited driver")
            finally:
                edit.write_bytes(original)
        metadata = payload(name, saved)
        if not dev and metadata["text_bytes"] is not None:
            metadata["static"] = disassembly(saved, hot, go=name == "go")
        receipts[name] = dict(safety=safety, clean_s=clean, incremental_s=incremental, plan=plan,
                              **metadata)
        bins[name] = binary
    return bins, receipts
