#!/usr/bin/env python3
"""Verify the transported receipts and replay the statistics without a sandbox."""
import argparse
import hashlib
import json
import math
from statistics import median
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.report import MODERN, PAIRED, RUNTIME, V1, bfs_summary, summarize, markdown
from harness.build_contract import checked_host, checked_plans
from harness.oracles.http import (CASES, LATENCY_COUNT, LATENCY_WARMUPS, WINDOW_NS,
                                  parse_throughput, parse_wrk, percentile)


def checked_cases(env, timed=None):
    """Bind the timed commands to the full oracle set, not just a workload name."""
    lock = json.loads((Path(__file__).parent / "oracles" / "paired-v1.json").read_bytes())
    gates = {}
    for slug in env["workloads"]:
        expected = lock[slug]
        checks = [{k: v for k, v in row.items() if k != "variants"}
                  for row in env["checks"] if row["workload"] == slug]
        payload = json.dumps(checks, sort_keys=True, separators=(",", ":")).encode()
        if len(checks) != expected["checks"] or hashlib.sha256(payload).hexdigest() != expected["sha256"]:
            raise ValueError(f"missing or changed independent checks for {slug}")
        # Ordinals refer to the ordered oracle transcript within this workload.
        for name, ordinal in expected["timed_checks"].items():
            gate = checks[ordinal - 1]
            if gate["reject"] or name in gates:
                raise ValueError(f"no unique successful check for {name}")
            gates[name] = gate
    if gates.keys() != set(env["case_order"]) or len(gates) != len(env["case_order"]):
        raise ValueError("timed cases differ from the oracle contract")
    if timed is not None:
        if [case["name"] for case in timed] != env["case_order"]:
            raise ValueError("wrong timed case order")
        for case in timed:
            name = case["name"]
            gate = gates[name]
            if gate["workload"] == "http":
                matches = all(case.get(k) == v for k, v in next(c for c in CASES if c["name"] == name).items())
            else:
                shards = case.get("shards") or []
                expected_shards = []
                if gate["workload"] == "jq" and gate["cores"] == 4:
                    stem = Path(gate["files"][0]).stem
                    expected_shards = [f"{stem}-{i}.ndjson" for i in range(4)]
                matches = (case["mode"] == gate["mode"]
                           and [Path(p).name for p in shards] == expected_shards
                           and len({Path(p).parent for p in shards or case["paths"]}) == 1
                           and [Path(p).name for p in case["paths"]] == gate["files"])
            if not matches or case["slug"] != gate["workload"] or case["cores"] != gate["cores"]:
                raise ValueError(f"timed invocation differs from check for {name}")
    return {name: gate["cores"] for name, gate in gates.items()}


def _finite(value):
    # JSON booleans compare equal to 0 and 1 in Python.
    return type(value) in (int, float) and math.isfinite(value)


def _matches_load(row, expected):
    return all(_finite(row.get(k)) and row[k] == v for k, v in expected.items())


def verify_profiles(env, names):
    events = set(env["perf"]["supported"])
    loads = env.get("profile_loads", {})
    # The early pilot format did not store the request count that goes
    # with a particular server profile. Never pair it with a timed sample.
    required = {c for c in env["profiles"] if c.startswith("http/")
                and events and "accounting" in env}
    if set(loads) != required:
        raise ValueError("wrong set of HTTP profile loads")
    for case, profiles in env["profiles"].items():
        if sorted(profiles) != names:
            raise ValueError("missing profile")
        for counters in profiles.values():
            if set(counters or {}) != events or any(
                    type(v) is not int or v < 0 for v in (counters or {}).values()):
                raise ValueError("invalid hardware counter set")
        if case in required:
            if sorted(loads[case]) != names:
                raise ValueError("missing HTTP profile load")
            for load in loads[case].values():
                if (type(load["requests"]) is not int or load["requests"] <= 0
                        or not _finite(load["rps"]) or load["rps"] <= 0):
                    raise ValueError("invalid HTTP profile load")
                if env.get("comparison") in PAIRED:
                    config = env["latency_client"]["cases"][case]
                    expected = parse_throughput(load["throughput"], config)
                    expected["requests"] += expected["drained_requests"]
                    if not _matches_load(load, expected):
                        raise ValueError("inconsistent HTTP profile load")


def verify_sample(row, cores, policy=V1):
    case = row["case"]
    http = case.startswith("http/")
    workers = cores if case.startswith(("jq/", "http/")) else 1
    peaks = row["worker_peaks_kib"]
    if len(peaks) != workers or any(type(p) is not int or p < 0 for p in peaks):
        raise ValueError("wrong number of measured workers or invalid peak")
    if not http:
        if row.keys() & {"rps", "throughput", "client_cores", "client_cpu_s", "requests",
                         "server_cores", "worker_cpu_s", "server_window_ns",
                         "drained_requests", "p99_us", "latency_100ns", "wrk"}:
            raise ValueError("HTTP metric on file workload")
    if policy in MODERN:
        probes = row.get("probe_cpus_ns")
        cpus = {"2"} if cores == 1 else {"0", "1", "2", "3"}
        if (not isinstance(probes, dict) or probes.keys() != cpus
                or any(type(t) is not int or t <= 0 for t in probes.values())
                or not _finite(row.get("probe_ns")) or row["probe_ns"] != median(probes.values())):
            raise ValueError("missing or invalid worker speed sentinel")
    elif "probe_cpus_ns" in row:
        raise ValueError("unexpected worker speed sentinel")
    elif not http and cores == 1:
        if type(row.get("probe_ns")) is not int or row["probe_ns"] <= 0:
            raise ValueError("missing serial speed sentinel")
    elif "probe_ns" in row:
        raise ValueError("unexpected serial speed sentinel")
    if not _finite(row.get("wall_s")) or row["wall_s"] <= 0:
        raise ValueError("invalid elapsed time")
    for key in ("user_s", "system_s"):
        if not _finite(row.get(key)) or row[key] < 0:
            raise ValueError("missing or invalid process accounting")
    for key in ("minor_faults", "major_faults", "voluntary_switches", "involuntary_switches"):
        if type(row.get(key)) is not int or row[key] < 0:
            raise ValueError("missing or invalid process accounting")
    if http:
        # The outer monotonic timer encloses the entire native client run.
        if row["wall_s"] < WINDOW_NS / 1e9:
            raise ValueError("HTTP elapsed time shorter than throughput window")
        cpu = row["user_s"] + row["system_s"]
        by_worker = row.get("worker_cpu_s")
        cores_used = cpu / row["wall_s"]
        if policy == RUNTIME:
            usage = row.get("server_window_ns")
            # wait4 reports microseconds; process clocks report nanoseconds.
            if (type(usage) is not int or usage <= 0 or usage > cpu * 1e9 + 2000 * workers
                    or usage > workers * row["wall_s"] * 1e9):
                raise ValueError("invalid HTTP server CPU window")
            cores_used = usage / WINDOW_NS
        elif "server_window_ns" in row:
            raise ValueError("unexpected HTTP server CPU window")
        if (not isinstance(by_worker, list) or len(by_worker) != workers
                or any(not _finite(v) or v < 0 for v in by_worker)
                or not math.isclose(sum(by_worker), cpu, rel_tol=1e-12)
                or not _finite(row.get("server_cores")) or row["server_cores"] != cores_used):
            raise ValueError("inconsistent HTTP server CPU accounting")


def verify(directory, revision=None, rounds=None, *, git=False, include_samples=False):
    files = ("env.json", "samples.jsonl", "summary.json", "report.md")
    data = {name: (directory / name).read_bytes() for name in files}
    manifest = "".join(f"{hashlib.sha256(blob).hexdigest()}  {name}\n" for name, blob in data.items())
    if manifest != (directory / "SHA256SUMS").read_text():
        raise ValueError("receipt digest mismatch")
    env = json.loads(data["env.json"])
    if env.get("mode") == "dev" or env.get("comparison") == "dev":
        raise ValueError("dev receipts are unscored and cannot be verified as published runs")
    collection = directory / "collection.json"
    record = None
    if collection.exists():
        record = json.loads(collection.read_bytes())
        if (record["receipt_sha256"] != hashlib.sha256(manifest.encode()).hexdigest()
                or record["revision"] != env["revision"]
                or record["image_recipe_sha256"] != env["image_recipe_sha256"]
                or record["network"] != "offline" or record["command_exit"] != 0
                or record["guest_removed"] is not True):
            raise ValueError("inconsistent collection record")
    if env["network_policy"] != "offline" or (revision and env["revision"] != revision):
        raise ValueError("wrong sandbox policy or revision")
    names = sorted(env["builds"])
    if ((rounds is not None and rounds != env["rounds"]) or env["warmups"] != 2
            or "cpp" not in names or env["rounds"] not in (3 * len(names), 5 * len(names))):
        raise ValueError("wrong schedule")
    if not env["checks"] or not env["profiles"]:
        raise ValueError("missing checks or profiles")
    policy = env.get("comparison")
    paired = policy in PAIRED
    if policy not in (None, *PAIRED) or (
            not paired and "harness/oracles/paired-v1.json" in env["sources"]):
        raise ValueError("unknown or missing comparison policy")
    for check in env["checks"]:
        if sorted(check["variants"]) != names:
            raise ValueError("missing correctness run")
        workers = check["cores"] if check["workload"] in ("jq", "http") else 1
        for v in check["variants"].values():
            if v["sha256"] != check["sha256"] or len(v["exit"]) != workers or any(
                    type(code) is not int or (code <= 0 if check["reject"] else code != 0)
                    for code in v["exit"]):
                raise ValueError("invalid oracle receipt")
            if paired and check["workload"] == "http":
                accepted = v["accepted"]
                if (len(accepted) != workers or sum(accepted) != (128 if workers == 1 else 96)
                        or any(type(n) is not int or n <= 0 for n in accepted) or v["malformed"] != 32):
                    raise ValueError("incomplete HTTP protocol check")
    samples = [json.loads(line) for line in data["samples.jsonl"].splitlines()]
    if paired:
        checked_plans(env)
        checked_host(env)
        cores = checked_cases(env)
    client = env.get("latency_client", {})
    native = "throughput_ns" in client
    if native:
        expected = {c["name"]: dict(connections=c["connections"], pipeline=c["pipeline"],
                                    latency_pipeline=c["latency_pipeline"], threads=min(c["connections"], 4))
                    for c in CASES}
        if (client["throughput_ns"] != WINDOW_NS or client["cases"] != expected
                or client["samples"] != LATENCY_COUNT or client["bucket_ns"] != 100):
            raise ValueError("wrong HTTP load configuration")
        if policy in MODERN and (client.get("warmup_batches_per_connection") != LATENCY_WARMUPS
                                or client.get("client_cpus") != [4, 5, 6, 7]):
            raise ValueError("wrong HTTP warmup or client placement")
    for row in samples:
        if paired:
            verify_sample(row, cores[row["case"]], policy)
        if "accounting" in env:
            if (not row["worker_peaks_kib"] or type(row["peak_rss_kib"]) is not int
                    or sum(row["worker_peaks_kib"]) != row["peak_rss_kib"]):
                raise ValueError("inconsistent memory accounting")
        if row["case"].startswith("http/"):
            if not _finite(row["p99_us"]) or percentile(row["latency_100ns"]) != row["p99_us"]:
                raise ValueError("HTTP latency differs from histogram")
            load = (parse_throughput(row["throughput"], client["cases"][row["case"]],
                                     window_cpu=policy == RUNTIME)
                    if native else parse_wrk(row["wrk"]))
            if not _matches_load(row, load):
                raise ValueError("HTTP throughput differs from client log")
    cases = list(dict.fromkeys(r["case"] for r in samples))
    if set(cases) != set(env["profiles"]) or cases != env.get("case_order", cases):
        raise ValueError("incomplete case list")
    selected = {case.split("/", 1)[0] for case in cases}
    if selected != set(env.get("workloads", selected)) or selected != {c["workload"] for c in env["checks"]}:
        raise ValueError("missing workload coverage")
    verify_profiles(env, names)
    if paired:
        if native != ("http" in selected) or ("bfs_diagnostics" in env) != ("bfs" in selected):
            raise ValueError("missing or unexpected native client or BFS diagnostics")
    summary = summarize(samples, cases, names, env["rounds"], policy=policy)
    if policy in MODERN and "bfs_diagnostics" in env:
        for group in env["bfs_diagnostics"]:
            for m in group["measurements"]:
                verify_sample(dict(m, case="bfs/diagnostic"), 4 if m["mode"].startswith("4t") else 1, policy)
                if m["peak_rss_kib"] != sum(m["worker_peaks_kib"]):
                    raise ValueError("inconsistent BFS diagnostic memory accounting")
        summary["bfs_diagnostics"] = bfs_summary(env["bfs_diagnostics"], names, summary)
    if summary != json.loads(data["summary.json"]):
        raise ValueError("summary differs from samples")
    if markdown(summary, env).encode() != data["report.md"]:
        raise ValueError("report differs from samples")
    supplement = directory / "disassembly.json"
    if supplement.exists():
        from harness import recount
        report = json.loads(supplement.read_bytes())
        recount.verify(report, env, data["env.json"])
        env["recounts"] = report["builds"]
        print(f"verified address counts for {len(names)} identical rebuilds")
    if git:
        from harness import provenance
        provenance.check(env, record)
    print(f"verified {len(files)} artifacts, {len(samples)} samples, {len(env['checks'])} checks per build")
    if include_samples:
        return env, summary, samples
    return env, summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--revision")
    p.add_argument("--rounds", type=int)
    p.add_argument("--git", action="store_true",
                   help="also check sources, tool and input locks against the recorded Git commit")
    a = p.parse_args()
    verify(a.directory, a.revision, a.rounds, git=a.git)
