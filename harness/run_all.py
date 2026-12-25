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
from harness.runtime_contract import RUNTIMES

ARTIFACTS = ("env.json", "samples.jsonl", "summary.json", "report.md")
DEFAULT = ("zlib", "jq", "http", "btree", "bfs", "raster2d", "cdcl-sat",
           "mini-wasm", "mini-sql", "mini-uv")
HOT = {"jq": ["parse_value", "parseValue", "json_tape", "jq.main.", "jq::", ".jq."],
       "http": ["header_len", "parse_request", "bench_http(", "http.main.", "::http::", ".http.", "Client::"],
       "zlib": ["inflate_block", "inflate_gzip", "Huff::", "Huff.", ".zlib.", "zlib::",
                "huff_build", "inflateGzip", "zlib.main."]}


def write(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n")


def check(bins, notes, slug, mode, paths, expected, *, cores=1, shards=None, dev=False):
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
                    for cmd in measure.processes_for(binary, case, dev=dev)]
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
    dev = bool(getattr(args, "dev", False))
    if not dev:
        if args.variants or args.cases or args.skip_checks or args.warmups is not None or args.with_perf:
            raise ValueError("--variants, --case, --skip-checks, --warmups and --with-perf require --dev")
        if os.environ.get("LANGBENCH_NETWORK") != "offline":
            raise RuntimeError("run the benchmark with an offline sandbox adapter")
    warmups = (0 if args.warmups is None else args.warmups) if dev else 2
    if warmups < 0:
        raise ValueError("warmups must be non-negative")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    extended = args.runtimes or bool(set(args.variants or ()) & RUNTIMES.keys())
    env = verify(dev=dev, runtimes=extended)
    if not dev and env["resources"]["affinity"] != list(range(8)):
        raise ValueError("limit the build and measurement guest to CPUs 0-7")
    env.update(revision=args.revision, started_utc=time.strftime("%FT%TZ", time.gmtime()),
               warmups=warmups, rounds=args.rounds, checks=[], profiles={}, workloads=list(args.workloads),
               comparison="dev" if dev else report.RUNTIME if extended else report.POLICY)
    if dev:
        env["mode"] = "dev"
        if args.skip_checks:
            env["checks_skipped"] = True
    available = sorted(build.plugins(runtimes=extended))
    if args.variants:
        unknown = [v for v in args.variants if v not in available]
        if unknown:
            raise ValueError(f"unknown variants: {', '.join(unknown)}")
        names = [v for v in available if v in args.variants]
    else:
        names = available
    if dev:
        if args.rounds < 1:
            raise ValueError("rounds must be at least 1 in --dev mode")
    elif args.rounds not in (3 * len(names), 5 * len(names)):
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
        bins, env["builds"] = build.build_all(scratch / "build", src, hot,
                                              selected=names, dev=dev)
        env["columns"] = list(bins)
        print("Skipping independent oracles (--dev --skip-checks)" if (dev and args.skip_checks)
              else "Running independent oracles", flush=True)
        cases = []

        def gate(*a, **kw):
            if dev and args.skip_checks:
                return
            check(bins, env["checks"], *a, dev=dev, **kw)

        if "zlib" in src:
            cases.extend(inflate.check(DATA, scratch, gate))
        if "jq" in src:
            cases.extend(queries.check(DATA, scratch, gate))
        if "http" in src:
            services = [c.copy() for c in http.CASES] if (dev and args.skip_checks) else http.check(bins, env["checks"], dev=dev)
            env["latency_client"] = http.prepare(scratch, services)
            cases.extend(services)
        diagnostics = []
        for slug, (workload, records) in registered.items():
            folder = DATA / slug
            extra = workload.diagnostic_cases(folder) if (slug == "bfs" and not dev) else []
            for record in [*records, *extra]:
                if not (dev and args.skip_checks):
                    print("Checking", record["name"], flush=True)
                    expected = None if record.get("reject") else workload.oracle(folder, record)
                    paths = [folder / record["file"]]
                    gate(slug, record["mode"], paths, expected, cores=record["cores"])
                else:
                    paths = [folder / record["file"]]
                case = dict(name=record["name"], slug=slug, mode=record["mode"],
                            paths=paths, cores=record["cores"])
                if record["timed"]:
                    cases.append(case)
                if slug == "bfs" and not dev and (record["timed"] or record in extra):
                    diagnostics.append(case)
        if dev and args.cases:
            cases = [c for c in cases if any(pat in c["name"] for pat in args.cases)]
        if not cases or len({c["name"] for c in cases}) != len(cases):
            raise ValueError("no benchmark cases or duplicate labels")
        env["case_order"] = [case["name"] for case in cases]
        if not dev:
            checked_plans(env)
            checked_cases(env, cases)
        env["accounting"] = measure.prepare(scratch, cases + diagnostics)
        if not dev:
            checked_host(env)
            if {c["slug"] for c in cases} != set(src):
                raise ValueError("workload has no timed cases")
        events = env["perf"]["supported"] if (not dev or args.with_perf) else []
        for case in cases:
            name = case["name"]
            if events:
                print("Profiling", name, flush=True)
            profiles = env["profiles"][name] = {}
            if events and case["slug"] == "http":
                loads = env.setdefault("profile_loads", {}).setdefault(name, {})
                for variant, binary in bins.items():
                    profiles[variant], loads[variant] = http.sample(binary, case, events, dev=dev)
            elif events:
                for variant, binary in bins.items():
                    profiles[variant] = measure.profile(binary, case, events, dev=dev)
            else:
                for variant in bins:
                    profiles[variant] = None
        write(out / "env.json", env)
        samples = []
        with (out / "samples.jsonl").open("x") as f:
            for case in cases:
                if not dev and case["slug"] == "bfs" and diagnostics:
                    print("Warming and timing BFS diagnostics", flush=True)
                    env["bfs_diagnostics"] = measure.bfs_diagnostics(bins, diagnostics)
                    write(out / "env.json", env)
                    diagnostics = []
                print("Timing", case["name"], flush=True)
                if case["slug"] == "http":
                    sample_fn = lambda b, c: http.sample(b, c, dev=dev, window_cpu=extended)
                else:
                    sample_fn = lambda b, c: measure.sample(b, c, dev=dev)
                warmup_orders = (list(report.dev_orders(names, warmups)) if dev
                                 else list(report.orders(names, len(names), paired=True))[:warmups])
                for order in warmup_orders:
                    for name in order:
                        sample_fn(bins[name], case)
                schedule = (report.dev_orders(names, args.rounds) if dev
                            else report.orders(names, args.rounds, paired=True))
                for i, order in enumerate(schedule):
                    for pos, name in enumerate(order):
                        row = dict(case=case["name"], variant=name, round=i, position=pos,
                                   **sample_fn(bins[name], case))
                        if not dev and case["slug"] != "http":
                            row.update(measure.probes(case))
                        samples.append(row)
                        f.write(json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n")
                    f.flush()
                    print(f"{case['name']} round {i + 1}/{args.rounds}", flush=True)
    if dev:
        summary = report.summarize_dev(samples, env["case_order"], names, args.rounds)
        report_text = report.markdown_dev(summary, env)
    else:
        summary = report.summarize(samples, env["case_order"], names, args.rounds, policy=env["comparison"])
        if "bfs_diagnostics" in env:
            summary["bfs_diagnostics"] = report.bfs_summary(env["bfs_diagnostics"], names, summary)
        report_text = report.markdown(summary, env)
    write(out / "summary.json", summary)
    (out / "report.md").write_text(report_text)
    (out / "SHA256SUMS").write_text("".join(f"{build.digest(out / p)}  {p}\n" for p in ARTIFACTS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--revision", required=True)
    parser.add_argument("--rounds", type=int)
    parser.add_argument("--runtimes", action="store_true", help="include Go, Java, Node.js and both Bun modes")
    parser.add_argument("--workloads", nargs="+", choices=DEFAULT, default=DEFAULT)
    parser.add_argument("--dev", action="store_true",
                        help="fast local iteration mode (unscored, relaxed host limits)")
    parser.add_argument("--variants", nargs="+",
                        help="subset of build variants to compile and run (requires --dev)")
    parser.add_argument("--warmups", type=int, default=None,
                        help="number of discarded warmup rounds (requires --dev)")
    parser.add_argument("--case", dest="cases", action="append", default=[],
                        help="substring filter for timed case names, repeatable (requires --dev)")
    parser.add_argument("--skip-checks", action="store_true",
                        help="skip independent oracle verification for rapid iteration (requires --dev)")
    parser.add_argument("--with-perf", action="store_true",
                        help="enable perf counter profiling in --dev mode")
    args = parser.parse_args()
    if args.rounds is None:
        args.rounds = 1 if args.dev else 30 if args.runtimes else 25
    execute(args)
