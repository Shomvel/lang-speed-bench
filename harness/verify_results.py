#!/usr/bin/env python3
"""Verify the transported receipts and replay the statistics without a sandbox."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.report import summarize, markdown
from harness.oracles.http import parse_wrk, percentile


def verify(directory, revision=None, rounds=None):
    files = ("env.json", "samples.jsonl", "summary.json", "report.md")
    data = {name: (directory / name).read_bytes() for name in files}
    manifest = "".join(f"{hashlib.sha256(blob).hexdigest()}  {name}\n" for name, blob in data.items())
    if manifest != (directory / "SHA256SUMS").read_text():
        raise ValueError("receipt digest mismatch")
    env = json.loads(data["env.json"])
    if env["network_policy"] != "offline" or (revision and env["revision"] != revision):
        raise ValueError("wrong sandbox policy or revision")
    if (rounds and rounds != env["rounds"]) or env["warmups"] != 2:
        raise ValueError("wrong schedule")
    names = sorted(env["builds"])
    if not env["checks"] or not env["profiles"]:
        raise ValueError("missing checks or profiles")
    for check in env["checks"]:
        if sorted(check["variants"]) != names:
            raise ValueError("missing correctness run")
        for v in check["variants"].values():
            if v["sha256"] != check["sha256"] or not v["exit"] or any(
                    (code <= 0 if check["reject"] else code != 0) for code in v["exit"]):
                raise ValueError("invalid oracle receipt")
    samples = [json.loads(line) for line in data["samples.jsonl"].splitlines()]
    for row in samples:
        if "accounting" in env:
            if not row["worker_peaks_kib"] or sum(row["worker_peaks_kib"]) != row["peak_rss_kib"]:
                raise ValueError("inconsistent memory accounting")
        if row["case"].startswith("http/"):
            if percentile(row["latency_100ns"]) != row["p99_us"]:
                raise ValueError("HTTP latency differs from histogram")
            if any(row[k] != v for k, v in parse_wrk(row["wrk"]).items()):
                raise ValueError("HTTP throughput differs from wrk log")
    cases = list(dict.fromkeys(r["case"] for r in samples))
    if set(cases) != set(env["profiles"]) or cases != env.get("case_order", cases):
        raise ValueError("incomplete case list")
    selected = {case.split("/", 1)[0] for case in cases}
    if selected != set(env.get("workloads", selected)) or selected != {c["workload"] for c in env["checks"]}:
        raise ValueError("missing workload coverage")
    events = set(env["perf"]["supported"])
    for profiles in env["profiles"].values():
        if sorted(profiles) != names:
            raise ValueError("missing profile")
        if any(set(counters or {}) != events for counters in profiles.values()):
            raise ValueError("wrong hardware event set")
    summary = summarize(samples, cases, names, env["rounds"])
    if summary != json.loads(data["summary.json"]):
        raise ValueError("summary differs from samples")
    if markdown(summary, env).encode() != data["report.md"]:
        raise ValueError("report differs from samples")
    print(f"verified {len(files)} artifacts, {len(samples)} samples, {len(env['checks'])} checks per build")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--revision")
    p.add_argument("--rounds", type=int)
    a = p.parse_args()
    verify(a.directory, a.revision, a.rounds)
