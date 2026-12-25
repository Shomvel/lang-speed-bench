#!/usr/bin/env python3
"""Replay a single run, then write a CSV table to stdout. Empty means unavailable."""
import argparse
from collections import defaultdict
from contextlib import redirect_stdout
import csv
from pathlib import Path
from statistics import median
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
            if "paired" in scores:
                row.update(paired_median=scores["paired"]["median"],
                           paired_iqr=scores["paired"]["iqr"],
                           ratio_of_medians=scores["ratio_of_medians"],
                           flags=",".join(scores["flags"]),
                           client_cores=scores.get("client_cores", {}).get("median"),
                           server_cores=scores.get("server_cores", {}).get("median"),
                           requests_per_throughput_burst=env.get("latency_client", {}).get(
                               "cases", {}).get(case, {}).get("pipeline"),
                           probe_ns=scores.get("probe_ns", {}).get("median"))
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
                   debug_bytes=build.get("debug_bytes"), compile_jobs=build.get("plan", {}).get("compile_jobs"),
                   incremental_s=build["incremental_s"], stripped_bytes=build["stripped_bytes"],
                   text_bytes=build["text_bytes"], artifact_bytes=build["bytes"], binary_sha256=build["sha256"],
                   recounted_instructions=recount.get("instructions"),
                   allocator_imports=" ".join(build.get("allocator_imports", [])))


def symbols(env, summary):
    for variant, build in env["builds"].items():
        recount = env.get("recounts", {}).get(variant, {})
        by_workload = build.get("static", {}).get("by_workload", dict.fromkeys(env.get("workloads", []), {}))
        for workload, matches in by_workload.items():
            # Preserve missing symbols (e.g. after inlining) as empty cells.
            if recount:
                items = [(s[0], s[2], s[-1]) for s in recount["selected"][workload]]
            else:
                items = [(k, None, v) for k, v in sorted(matches.items(), key=lambda p: -p[1])]
            for symbol, address, count in items or [(None, None, None)]:
                yield dict(variant=variant, workload=workload, symbol=symbol, address=address,
                           static_instructions=count)


def rotations(summary, samples):
    """Compare balanced blocks; every build occupies every position once per block."""
    groups = defaultdict(list)
    for row in samples:
        case = row["case"]
        result = summary["results"][case]
        cycle = row["round"] // len(result["variants"])
        groups[case, cycle, row["variant"]].append(row[result["metric"]])
    for case, result in summary["results"].items():
        metric, variants = result["metric"], result["variants"]
        width = len(variants)
        for i in range(summary["rounds"] // width):
            ref = median(groups[case, i, "cpp"])
            for variant in variants:
                value = median(groups[case, i, variant])
                ratio = value / ref if metric == "rps" else ref / value
                row = dict(case=case, variant=variant, rotation=i + 1,
                           first_round=i * width + 1, last_round=(i + 1) * width,
                           metric=metric, median=value, cpp_median=ref, speedup_vs_cpp=ratio)
                if "paired" in variants[variant]:
                    pairs = zip(groups[case, i, variant], groups[case, i, "cpp"], strict=True)
                    paired = median(x / y if metric == "rps" else y / x for x, y in pairs)
                    flags = variants[variant]["flags"]
                    row.update(paired_median=paired, ratio_of_medians=ratio,
                               flags=",".join(flags), speedup_vs_cpp=None if flags else paired)
                yield row


TABLES = {"cases": cases, "builds": builds, "symbols": symbols}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--git", action="store_true", help="also check the original commit and input locks")
    parser.add_argument("--table", choices=[*TABLES, "rotations"], default="cases")
    args = parser.parse_args()
    with redirect_stdout(sys.stderr):
        env, summary, samples = verify(args.directory, git=args.git, include_samples=True)
    rows = rotations(summary, samples) if args.table == "rotations" else TABLES[args.table](env, summary)
    writer = None
    for row in rows:
        row = dict(revision=env["revision"], started_utc=env["started_utc"], **row)
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)


if __name__ == "__main__":
    main()
