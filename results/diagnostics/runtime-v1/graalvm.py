#!/usr/bin/env python3
"""Compare one Java JAR on HotSpot and as a GraalVM Native Image (unscored)."""
import argparse
from functools import partial
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from env import extras
from env.verify import DATA, verify
from harness import build, measure, report, run_all
from harness.oracles import http, inflate, queries
from harness.runtime_contract import plan_for
from harness.verify_results import checked_cases, verify_sample

NAMES = ["java", "native-image"]
ROUNDS, WARMUPS = 30, 2
COMMAND = ["native-image", "--no-fallback", "-O2", "-march=x86-64-v3", "--parallelism=8",
           "-J-Xmx8g", "-jar", "java.jar", "bench-native"]
GRAAL = {
    "bin/native-image": "76d3fce45ee0a88c96e357463906bdac39fcd22182621149d2c1a9f5cce7bd8f",
    "lib/modules": "186ca075064e16b160c386bd583c1e2a06223b36a0933edccd1694f308553663",
}


def compile_image(scratch, sources, env):
    lock = json.loads((ROOT / "env/runtimes.lock.json").read_bytes())["jdk"]
    for rel, digest in lock["binaries"].items():
        path = Path(os.environ["JAVA_HOME"]) / Path(rel).relative_to("jdk")
        on_path = path.parent.name != "bin" or path.samefile(shutil.which(path.name))
        if build.digest(path) != digest or not on_path:
            raise ValueError(f"wrong Temurin installation: {rel}")
    bins, builds = build.build_all(scratch / "build", sources, {}, selected=["java"], dev=True)
    jar = scratch / "build/java/java.jar"
    graal = Path(os.environ["GRAALVM_HOME"]).resolve()
    if any(build.digest(graal / k) != v for k, v in GRAAL.items()):
        raise ValueError("expected GraalVM Community 25.0.1 for Linux x64")
    tools = dict(os.environ, JAVA_HOME=str(graal), PATH=f"{graal}/bin:{os.environ['PATH']}", LC_ALL="C")
    compiler = graal / "bin/native-image"
    version = subprocess.check_output([compiler, "--version"], text=True, env=tools)
    env.update(temurin=lock, graalvm=version, graal_files=GRAAL)
    image = jar.with_name("bench-native")
    cmd = COMMAND
    print(version, shlex.join(cmd), flush=True)
    start = time.monotonic_ns()
    with subprocess.Popen(cmd, cwd=jar.parent, env=tools) as proc:
        usage = measure.reap(proc)
    elapsed = (time.monotonic_ns() - start) / 1e9
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, cmd)
    deps = subprocess.check_output(["ldd", image], text=True)
    kind = subprocess.check_output(["file", "-b", image], text=True)
    if ("ELF 64-bit" not in kind or "libjvm" in deps or "not found" in deps
            or build.digest(jar) != builds["java"]["sha256"]):
        raise ValueError("expected a standalone ELF and an unchanged JAR")
    # Both commands enter through one exec-only shell, including for startup.
    runner = scratch / "native.sh"
    runner.write_text(f'#!/bin/sh\nexec {shlex.quote(str(image))} -Xmx6g "$@"\n')
    runner.chmod(0o755)
    bins["native-image"] = runner
    builds["native-image"] = dict(command=cmd, compile_s=elapsed, usage=usage, file=kind.strip(),
                                  ldd=deps.splitlines(), bytes=image.stat().st_size,
                                  sha256=build.digest(image), jar_sha256=build.digest(jar))
    env["builds"] = builds
    print(f"Native Image: {elapsed:.3f} s, {image.stat().st_size} bytes", flush=True)
    return bins


def prepare_cases(scratch, bins, env, modules):
    gate = partial(run_all.check, bins, env["checks"])
    cases = inflate.check(DATA, scratch, gate) + queries.check(DATA, scratch, gate)
    services = http.check(bins, env["checks"])
    env["latency_client"] = http.prepare(scratch, services)
    cases.extend(services)
    for slug in run_all.DEFAULT:
        if slug in extras.BASE:
            continue
        folder = DATA / slug
        workload, records = extras.load(modules[slug], folder)
        if slug == "bfs":
            records = [*records, *workload.diagnostic_cases(folder)]
        for rec in records:
            print("Checking", rec["name"], flush=True)
            paths = [folder / rec["file"]]
            env["inputs"][slug + "/" + rec["file"]] = rec["sha256"]
            expected = None if rec.get("reject") else workload.oracle(folder, rec)
            gate(slug, rec["mode"], paths, expected, cores=rec["cores"])
            if rec["timed"]:
                cases.append(dict(name=rec["name"], slug=slug, mode=rec["mode"],
                                  paths=paths, cores=rec["cores"]))
    env["case_order"] = [c["name"] for c in cases]
    checked_cases(env, cases)
    env["accounting"] = measure.prepare(scratch, cases)
    return cases


def startup(bins):
    before = os.sched_getaffinity(0)
    timings = {k: [] for k in bins}
    try:
        os.sched_setaffinity(0, {2})
        for i, order in enumerate(report.orders(NAMES, WARMUPS + ROUNDS, paired=True)):
            for name in order:
                start = time.monotonic_ns()
                result = subprocess.run([bins[name], "--build-id"], capture_output=True, check=True)
                ns = time.monotonic_ns() - start
                if result.stdout != b"driver-v1\n" or result.stderr:
                    raise ValueError(f"wrong build: {name}, {result!r}")
                if i >= WARMUPS:
                    timings[name].append(ns)
    finally:
        os.sched_setaffinity(0, before)
    return timings


def sample(bins, cases, output):
    with output.open("x") as stream:
        for case in cases:
            name = case["name"]
            service = case["slug"] == "http"
            print("Timing", name, flush=True)
            for count in (WARMUPS, ROUNDS):
                for i, order in enumerate(report.orders(NAMES, count, paired=True)):
                    for pos, variant in enumerate(order):
                        binary = bins[variant]
                        values = (http.sample(binary, case, window_cpu=True) if service
                                  else measure.sample(binary, case))
                        if count == WARMUPS:
                            continue
                        if not service:
                            values.update(measure.probes(case))
                        row = dict(case=name, variant=variant, round=i, position=pos, **values)
                        stream.write(json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n")
                    if count == ROUNDS:
                        stream.flush()
                        print(f"{name} round {i + 1}/{count}", flush=True)


def summarize(out, env):
    cores = checked_cases(env)
    cases = env["case_order"]
    groups = {case: {n: [] for n in NAMES} for case in cases}
    slots = ((case, i, pos, name) for case in cases
             for i, order in enumerate(report.orders(NAMES, ROUNDS, paired=True))
             for pos, name in enumerate(order))
    with (out / "samples.jsonl").open() as stream:
        for expected, line in zip(slots, stream, strict=True):
            row = json.loads(line)
            case, _, _, name = expected
            if (row["case"], row["round"], row["position"], row["variant"]) != expected:
                raise ValueError("wrong case, round or order")
            verify_sample(row, cores[case], report.RUNTIME)
            if sum(row["worker_peaks_kib"]) != row["peak_rss_kib"]:
                raise ValueError("wrong memory accounting")
            if case.startswith("http/"):
                config = env["latency_client"]["cases"][case]
                load = http.parse_throughput(row["throughput"], config, window_cpu=True)
                if (any(row[k] != v for k, v in load.items())
                        or row["p99_us"] != http.percentile(row["latency_100ns"])):
                    raise ValueError("inconsistent HTTP result")
            groups[case][name].append(row)

    results = {}
    for case, variants in groups.items():
        metric = "rps" if case.startswith("http/") else "wall_s"
        compared = report.compare(variants["native-image"], variants["java"], metric, policy=report.RUNTIME)
        keys = [metric, "peak_rss_kib"] + (["p99_us"] if metric == "rps" else [])
        results[case] = dict(metric=metric, **compared, variants={
            n: {k: report.distribution([r[k] for r in rows]) for k in keys}
            for n, rows in variants.items()})
    return dict(startup_ms={k: report.distribution([ns / 1e6 for ns in env["startup_ns"][k]])
                            for k in NAMES}, results=results)


def render(env, summary):
    jar, native = (env["builds"][k] for k in NAMES)
    start = summary["startup_ms"]
    lines = [
        "# Java: HotSpot and GraalVM Native Image (separate diagnostic)", "",
        f"Revision `{env['revision']}`. One JAR, two launchers, 6 GiB heap limits. "
        f"{WARMUPS} discarded warmups and {ROUNDS} position-balanced rounds per case. "
        "Each file measurement starts a fresh process. HTTP uses fresh servers for "
        "throughput and latency; p99 is the median batch p99 in µs.", "",
        f"Building the {jar['bytes']:,}-byte JAR took {jar['clean_s']:.3f} s. "
        f"Native Image took another {native['compile_s']:.3f} s "
        f"({native['usage']['maxrss_kib']/1024:.1f} MiB peak RSS), producing a "
        f"{native['bytes']:,}-byte ELF. The JAR excludes the JVM.", "",
        f"Median process launch through exit for `--build-id` on CPU 2: "
        f"{start['java']['median']:.3f} ms (JVM), {start['native-image']['median']:.3f} ms (native). "
        "Includes the wrapper, output capture and Python launcher overhead with warm file caches.", "",
        "Cells show medians. Ratios above 1 favor Native Image. A flag replaces the "
        "ratio when the runtime-v1 stability checks fail. The numbers here are "
        "independent of the ten-build run.", "",
        "| Case | Unit | JVM | Native | Native / JVM speed or flags | JVM / native peak MiB |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for case in env["case_order"]:
        result = summary["results"][case]
        metric = result["metric"]
        unit, scale = ("ms", 1000) if metric == "wall_s" else ("req/s", 1)
        row, peaks = [case, unit], []
        for name in NAMES:
            data = result["variants"][name]
            cell = f"{data[metric]['median'] * scale:,.2f}"
            if metric == "rps":
                cell += f", p99 {data['p99_us']['median']:.1f}"
            row.append(cell)
            peaks.append(f"{data['peak_rss_kib']['median'] / 1024:.1f}")
        row.append(", ".join(result["flags"]) or f"{result['paired']['median']:.2f}×")
        row.append(" / ".join(peaks))
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def manifest(out):
    return "".join(f"{build.digest(out / f)}  {f}\n" for f in run_all.ARTIFACTS)


def check_run(out, env):
    if (env["network_policy"] != "offline" or env["mode"] != "diagnostic"
            or env["rounds"] != ROUNDS or env["warmups"] != WARMUPS
            or env["workloads"] != list(run_all.DEFAULT) or set(env["builds"]) != set(NAMES)
            or set(env["startup_ns"]) != set(NAMES)):
        raise ValueError("wrong experiment or schedule")
    for times in env["startup_ns"].values():
        if len(times) != ROUNDS or any(type(ns) is not int or ns <= 0 for ns in times):
            raise ValueError("incomplete startup data")
    jar, native = (env["builds"][n] for n in NAMES)
    if (env["temurin"] != json.loads((ROOT / "env/runtimes.lock.json").read_bytes())["jdk"]
            or env["graal_files"] != GRAAL or jar["plan"] != plan_for("java", run_all.DEFAULT)
            or native["command"] != COMMAND or native["jar_sha256"] != jar["sha256"]
            or "ELF 64-bit" not in native["file"] or any("libjvm" in dep for dep in native["ldd"])):
        raise ValueError("mismatched toolchain, build plan or JAR")
    for check in env["checks"]:
        if set(check["variants"]) != set(NAMES):
            raise ValueError("incomplete correctness check")
        workers = check["cores"] if check["workload"] in ("http", "jq") else 1
        for result in check["variants"].values():
            if (result["sha256"] != check["sha256"] or len(result["exit"]) != workers
                    or any(type(rc) is not int or (rc <= 0 if check["reject"] else rc != 0)
                           for rc in result["exit"])):
                raise ValueError("wrong output or exit code")
    if (out / "collection.json").exists():
        record = json.loads((out / "collection.json").read_bytes())
        if (any(record[k] != env[k] for k in ("revision", "script_sha256", "image_recipe_sha256"))
                or record["receipt_sha256"] != build.digest(out / "SHA256SUMS")
                or record["command_exit"] != 0 or record["guest_removed"] is not True):
            raise ValueError("inconsistent collection record")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    action = p.add_mutually_exclusive_group(required=True)
    action.add_argument("--revision", help="Git commit of the offline source archive")
    action.add_argument("--verify", action="store_true", help="replay a previous output directory")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    out = args.out.resolve()
    if args.verify:
        env = json.loads((out / "env.json").read_bytes())
        check_run(out, env)
        summary = summarize(out, env)
        if (manifest(out) != (out / "SHA256SUMS").read_text()
                or summary != json.loads((out / "summary.json").read_bytes())
                or render(env, summary) != (out / "report.md").read_text()):
            raise ValueError("diagnostic receipt mismatch")
        print("Verified hashes and replayed", len(summary["results"]), "cases")
        return

    out.mkdir(parents=True, exist_ok=False)
    env = verify()
    if env["network_policy"] != "offline" or env["resources"]["affinity"] != list(range(8)):
        raise RuntimeError("expected an offline guest on CPUs 0–7")
    env.update(revision=args.revision, mode="diagnostic", rounds=ROUNDS, warmups=WARMUPS,
               workloads=run_all.DEFAULT, checks=[], script_sha256=build.digest(Path(__file__)))
    modules = extras.discover()
    sources = {s: ROOT / "workloads/atomic" / s if s in extras.BASE else modules[s].parent
               for s in run_all.DEFAULT}
    with tempfile.TemporaryDirectory(prefix="graal-") as tmp:
        scratch = Path(tmp)
        bins = compile_image(scratch, sources, env)
        cases = prepare_cases(scratch, bins, env, modules)
        env["startup_ns"] = startup(bins)
        for name, times in env["startup_ns"].items():
            print(f"{name}: {len(env['checks'])} checks; median startup "
                  f"{report.distribution(times)['median'] / 1e6:.3f} ms", flush=True)
        run_all.write(out / "env.json", env)
        sample(bins, cases, out / "samples.jsonl")
    summary = summarize(out, env)
    run_all.write(out / "summary.json", summary)
    (out / "report.md").write_text(render(env, summary))
    (out / "SHA256SUMS").write_text(manifest(out))


if __name__ == "__main__":
    main()
