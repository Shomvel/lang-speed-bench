#!/usr/bin/env python3
"""Replay a single run, then write a CSV table to stdout. Empty means unavailable."""
import argparse
from contextlib import redirect_stdout
import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.verify_results import verify


def cases(env, summary):
    for case, group in summary["results"].items():
        metric = group["metric"]
        for variant, scores in group["variants"].items():
            dist = scores[metric]
            row = dict(case=case, variant=variant, safety=env["builds"][variant]["safety"],
                       rounds=summary["rounds"], metric=metric,
                       **{k: dist[k] for k in ("median", "mad", "iqr", "min", "max")},
                       speedup_vs_cpp=scores["speedup"])
            # The pipeline depth describes the *separate* tail latency capture.
            batch = None
            if "p99_us" in scores:
                batch = 1 if case.startswith("http/health/") else 16
            row["requests_per_latency_batch"] = batch
            for k in ("median", "mad", "iqr"):
                row["p99_us_" + k] = scores.get("p99_us", {}).get(k)
            for k in ("peak_rss_kib", "user_s", "system_s", "minor_faults", "major_faults",
                      "voluntary_switches", "involuntary_switches"):
                row[k + "_median"] = scores.get(k, {}).get("median")
            # These are single raw profiles, never medians or timed samples.
            load = env.get("profile_loads", {}).get(case, {}).get(variant, {})
            row["profile_requests"] = load.get("requests")
            counts = env["profiles"][case][variant] or {}
            for event in env["perf"]["events"]:
                row["profile_" + event.lower().replace("-", "_")] = counts.get(event)
            yield row


def builds(env, summary):
    for variant, build in env["builds"].items():
        recount = env.get("recounts", {}).get(variant, {})
        yield dict(variant=variant, safety=build["safety"], clean_s=build["clean_s"],
                   incremental_s=build["incremental_s"], stripped_bytes=build["stripped_bytes"],
                   text_bytes=build["text_bytes"], binary_sha256=build["sha256"],
                   recounted_instructions=recount.get("instructions"),
                   allocator_imports=" ".join(build.get("allocator_imports", [])))


def symbols(env, summary):
    for variant, build in env["builds"].items():
        recount = env.get("recounts", {}).get(variant, {})
        for workload, matches in build["static"]["by_workload"].items():
            # Preserve missing symbols (e.g. after inlining) as empty cells.
            if recount:
                items = [(s[0], s[2], s[-1]) for s in recount["selected"][workload]]
            else:
                items = [(k, None, v) for k, v in sorted(matches.items(), key=lambda p: -p[1])]
            for symbol, address, count in items or [(None, None, None)]:
                yield dict(variant=variant, workload=workload, symbol=symbol, address=address,
                           static_instructions=count)


TABLES = {"cases": cases, "builds": builds, "symbols": symbols}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--git", action="store_true", help="also check the original commit and input locks")
    parser.add_argument("--table", choices=TABLES, default="cases")
    args = parser.parse_args()
    with redirect_stdout(sys.stderr):
        env, summary = verify(args.directory, git=args.git)
    writer = None
    for row in TABLES[args.table](env, summary):
        row = dict(revision=env["revision"], started_utc=env["started_utc"], **row)
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)


if __name__ == "__main__":
    main()
