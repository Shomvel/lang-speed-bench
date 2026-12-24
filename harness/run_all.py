#!/usr/bin/env python3
"""Build, validate, profile and time every selected workload in a single guest."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from env.verify import verify, DATA
from env import extras
from harness import build, measure, report
from harness.oracles import inflate, queries, http
from harness.verify_results import checked_cases
from harness.build_contract import checked_host, checked_plans

ARTIFACTS = ("env.json", "samples.jsonl", "summary.json", "report.md")
DEFAULT = ("zlib", "jq", "http", "btree", "bfs", "raster2d", "cdcl-sat",
           "mini-wasm", "mini-sql", "mini-uv")
HOT = {"jq": ["parse_value", "parseValue", "json_tape", "jq.main.", "jq::", ".jq."],
       "http": ["header_len", "parse_request", "bench_http(", "http.main.", "::http::", ".http.", "Client::"],
       "zlib": ["inflate_block", "inflate_gzip", "Huff::", "Huff.", ".zlib.", "zlib::",
                "huff_build", "inflateGzip", "zlib.main."]}


def write(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n")


def check(bins, notes, slug, mode, paths, expected, *, cores=1, shards=None):
    """Validate each variant independently, including the exact timed argv."""
    reject = expected is None
    want = hashlib.sha256(expected or b"").hexdigest()
    info = dict(workload=slug, mode=mode, files=[p.name for p in paths],
                reject=reject, sha256=want, bytes=len(expected or b""), cores=cores)
    info["variants"] = {}
    case = dict(slug=slug, mode=mode, paths=paths, cores=cores, shards=shards)
    for name, binary in bins.items():
        got = hashlib.sha256()
        with ExitStack() as stack:
            def run(job):
                cmd, stdout = job
                result = subprocess.run(cmd, cwd=(shards or paths)[0].parent, timeout=300,
                                        stdout=stdout, stderr=subprocess.PIPE)
                if result.stderr or not (result.returncode > 0 if reject else result.returncode == 0):
                    raise RuntimeError(f"{cmd}: exit {result.returncode}, stderr {result.stderr[:500]!r}")
                return result.returncode

            jobs = [(cmd, stack.enter_context(tempfile.TemporaryFile()))
                    for cmd in measure.processes_for(binary, case)]
            exits = measure.parallel(run, jobs)
            for _, stdout in jobs:
                stdout.seek(0)
                while chunk := stdout.read(1048576):
                    got.update(chunk)
        if got.hexdigest() != want:
            raise ValueError(f"{name} output mismatch on {slug}/{mode} {info['files']}: "
                             f"{got.hexdigest()} != {want}")
        info["variants"][name] = dict(exit=exits, sha256=got.hexdigest())
    notes.append(info)


def execute(args):
    if os.environ.get("LANGBENCH_NETWORK") != "offline":
        raise RuntimeError("run the benchmark with an offline sandbox adapter")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    env = verify()
    if env["resources"]["affinity"] != list(range(8)):
        raise ValueError("limit the build and measurement guest to CPUs 0-7")
    env.update(revision=args.revision, started_utc=time.strftime("%FT%TZ", time.gmtime()),
               warmups=2, rounds=args.rounds, checks=[], profiles={}, workloads=list(args.workloads),
               comparison=report.POLICY)
    names = sorted(build.plugins())
    if args.rounds not in (3 * len(names), 5 * len(names)):
        raise ValueError("use 3 or 5 complete cycles of all variants")
    if len(set(args.workloads)) != len(args.workloads):
        raise ValueError("duplicate workload")
    src, hot, registered = {}, {}, {}
    modules = extras.discover()
    for slug in args.workloads:
        if slug in HOT:
            src[slug] = ROOT / "workloads" / "atomic" / slug
            hot[slug] = HOT[slug]
        else:
            src[slug] = modules[slug].parent
            registered[slug] = extras.load(modules[slug], DATA / slug)
            _, records = registered[slug]
            for record in records:
                env["inputs"][slug + "/" + record["file"]] = record["sha256"]
            hot[slug] = sorted({hint for rec in records for hint in rec["hot"]})
    env["sources"] = {str(p.relative_to(ROOT)): build.digest(p)
                      for d in [ROOT / "env", ROOT / "harness", *src.values()] for p in sorted(d.rglob("*"))
                      if p.is_file() and "__pycache__" not in p.parts}
    with tempfile.TemporaryDirectory(prefix="aligned-") as tmp:
        scratch = Path(tmp)
        bins, env["builds"] = build.build_all(scratch / "build", src, hot)
        env["columns"] = list(bins)
        print("Running independent oracles", flush=True)
        cases = []

        def gate(*a, **kw):
            check(bins, env["checks"], *a, **kw)

        if "zlib" in src:
            cases.extend(inflate.check(DATA, scratch, gate))
        if "jq" in src:
            cases.extend(queries.check(DATA, scratch, gate))
        if "http" in src:
            services = http.check(bins, env["checks"])
            env["latency_client"] = http.prepare(scratch, services)
            cases.extend(services)
        diagnostics = []
        for slug, (workload, records) in registered.items():
            folder = DATA / slug
            extra = workload.diagnostic_cases(folder) if slug == "bfs" else []
            for record in [*records, *extra]:
                print("Checking", record["name"], flush=True)
                expected = None if record.get("reject") else workload.oracle(folder, record)
                paths = [folder / record["file"]]
                gate(slug, record["mode"], paths, expected, cores=record["cores"])
                case = dict(name=record["name"], slug=slug, mode=record["mode"],
                            paths=paths, cores=record["cores"])
                if record["timed"]:
                    cases.append(case)
                if slug == "bfs" and (record["timed"] or record in extra):
                    diagnostics.append(case)
        if not cases or len({c["name"] for c in cases}) != len(cases):
            raise ValueError("no benchmark cases or duplicate labels")
        env["case_order"] = [case["name"] for case in cases]
        checked_plans(env)
        checked_cases(env, cases)
        env["accounting"] = measure.prepare(scratch, cases + diagnostics)
        checked_host(env)
        if {c["slug"] for c in cases} != set(src):
            raise ValueError("workload has no timed cases")
        events = env["perf"]["supported"]
        for case in cases:
            name = case["name"]
            print("Profiling", name, flush=True)
            profiles = env["profiles"][name] = {}
            if events and case["slug"] == "http":
                loads = env.setdefault("profile_loads", {}).setdefault(name, {})
                for variant, binary in bins.items():
                    profiles[variant], loads[variant] = http.sample(binary, case, events)
            else:
                for variant, binary in bins.items():
                    profiles[variant] = measure.profile(binary, case, events)
        write(out / "env.json", env)
        samples = []
        with (out / "samples.jsonl").open("x") as f:
            for case in cases:
                if case["slug"] == "bfs" and diagnostics:
                    print("Warming and timing BFS diagnostics", flush=True)
                    env["bfs_diagnostics"] = measure.bfs_diagnostics(bins, diagnostics)
                    write(out / "env.json", env)
                    diagnostics = []
                print("Timing", case["name"], flush=True)
                sample = http.sample if case["slug"] == "http" else measure.sample
                for order in list(report.orders(names, len(names), paired=True))[:2]:
                    for name in order:
                        sample(bins[name], case)
                for i, order in enumerate(report.orders(names, args.rounds, paired=True)):
                    for pos, name in enumerate(order):
                        row = dict(case=case["name"], variant=name, round=i, position=pos,
                                   **sample(bins[name], case))
                        if case["slug"] != "http":
                            row.update(measure.probes(case))
                        samples.append(row)
                        f.write(json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n")
                    f.flush()
                    print(f"{case['name']} round {i + 1}/{args.rounds}", flush=True)
    summary = report.summarize(samples, env["case_order"], names, args.rounds, policy=report.POLICY)
    if "bfs_diagnostics" in env:
        summary["bfs_diagnostics"] = report.bfs_summary(env["bfs_diagnostics"], names, summary)
    write(out / "summary.json", summary)
    (out / "report.md").write_text(report.markdown(summary, env))
    (out / "SHA256SUMS").write_text("".join(f"{build.digest(out / p)}  {p}\n" for p in ARTIFACTS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--revision", required=True)
    parser.add_argument("--rounds", type=int, default=25)
    parser.add_argument("--workloads", nargs="+", choices=DEFAULT, default=DEFAULT)
    execute(parser.parse_args())
