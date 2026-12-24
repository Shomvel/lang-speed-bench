#!/usr/bin/env python3
"""Verify the transported receipts and replay the statistics without a sandbox."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.report import summarize, markdown
from harness.oracles.http import CASES, WINDOW_NS, parse_throughput, parse_wrk, percentile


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
                        or not math.isfinite(load["rps"]) or load["rps"] <= 0):
                    raise ValueError("invalid HTTP profile load")


def verify(directory, revision=None, rounds=None, *, git=False, include_samples=False):
    files = ("env.json", "samples.jsonl", "summary.json", "report.md")
    data = {name: (directory / name).read_bytes() for name in files}
    manifest = "".join(f"{hashlib.sha256(blob).hexdigest()}  {name}\n" for name, blob in data.items())
    if manifest != (directory / "SHA256SUMS").read_text():
        raise ValueError("receipt digest mismatch")
    env = json.loads(data["env.json"])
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
    for check in env["checks"]:
        if sorted(check["variants"]) != names:
            raise ValueError("missing correctness run")
        workers = check["cores"] if check["workload"] in ("jq", "http") else 1
        for v in check["variants"].values():
            if v["sha256"] != check["sha256"] or len(v["exit"]) != workers or any(
                    (code <= 0 if check["reject"] else code != 0) for code in v["exit"]):
                raise ValueError("invalid oracle receipt")
    samples = [json.loads(line) for line in data["samples.jsonl"].splitlines()]
    client = env.get("latency_client", {})
    native = "throughput_ns" in client
    if native:
        expected = {c["name"]: dict(connections=c["connections"], pipeline=c["pipeline"],
                                    threads=min(c["connections"], 4)) for c in CASES}
        if client["throughput_ns"] != WINDOW_NS or client["cases"] != expected:
            raise ValueError("wrong HTTP load configuration")
    for row in samples:
        if "accounting" in env:
            if not row["worker_peaks_kib"] or sum(row["worker_peaks_kib"]) != row["peak_rss_kib"]:
                raise ValueError("inconsistent memory accounting")
        if row["case"].startswith("http/"):
            if percentile(row["latency_100ns"]) != row["p99_us"]:
                raise ValueError("HTTP latency differs from histogram")
            load = (parse_throughput(row["throughput"], client["cases"][row["case"]])
                    if native else parse_wrk(row["wrk"]))
            if any(row[k] != v for k, v in load.items()):
                raise ValueError("HTTP throughput differs from client log")
    cases = list(dict.fromkeys(r["case"] for r in samples))
    if set(cases) != set(env["profiles"]) or cases != env.get("case_order", cases):
        raise ValueError("incomplete case list")
    selected = {case.split("/", 1)[0] for case in cases}
    if selected != set(env.get("workloads", selected)) or selected != {c["workload"] for c in env["checks"]}:
        raise ValueError("missing workload coverage")
    verify_profiles(env, names)
    summary = summarize(samples, cases, names, env["rounds"])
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
