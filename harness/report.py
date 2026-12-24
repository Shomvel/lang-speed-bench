"""Pure schedule and aggregation logic; all outliers remain in the sample file."""
from collections import defaultdict
import statistics as stats
import math


def orders(names, rounds):
    if rounds % len(names):
        raise ValueError("rounds must be a multiple of the number of variants")
    for i in range(rounds):
        # Rotate one position per round. Reverse alternate cycles for carryover.
        group = names if (i // len(names)) % 2 == 0 else names[::-1]
        k = i % len(names)
        yield group[k:] + group[:k]


def distribution(values):
    if not all(math.isfinite(x) and x >= 0 for x in values):
        raise ValueError("invalid metric")
    median = stats.median(values)
    q1, _, q3 = stats.quantiles(values, n=4, method="inclusive")
    return dict(median=median, mad=stats.median(abs(x - median) for x in values),
                iqr=q3 - q1, min=min(values), max=max(values))


def summarize(samples, cases, names, rounds):
    groups = defaultdict(list)
    slots = []
    for row in samples:
        groups[row["case"], row["variant"]].append(row)
        slots.append((row["case"], row["round"], row["position"], row["variant"]))
    expected = [(c, i, pos, v) for c in cases
                       for i, order in enumerate(orders(names, rounds))
                       for pos, v in enumerate(order)]
    if slots != expected:
        raise ValueError("incomplete, duplicated or out-of-order samples")
    result = {}
    for case in cases:
        variants = {}
        for name in names:
            rows = groups[case, name]
            keys = [k for k, x in rows[0].items()
                    if k not in ("round", "position") and type(x) in (float, int)]
            variants[name] = {k: distribution([r[k] for r in rows]) for k in keys}
        metric = "rps" if "rps" in variants["cpp"] else "wall_s"
        baseline = variants["cpp"][metric]["median"]
        for scores in variants.values():
            value = scores[metric]["median"]
            scores["speedup"] = value / baseline if metric == "rps" else baseline / value
        result[case] = dict(metric=metric, variants=variants)
    return dict(rounds=rounds, count=len(samples), results=result)

def markdown(summary, env):
    # JSON is serialized with sorted object keys, while a plugin can declare
    # several builds in a deliberate order. Preserve that order explicitly.
    columns = env.get("columns", ["blood", "cpp", "rust", "zig-safe", "zig-fast"])
    if sorted(columns) != sorted(env["builds"]):
        raise ValueError("build list does not match report columns")
    builds = {k: env["builds"][k] for k in columns}
    heading = " | ".join(f"{k} [{v['safety']}]" for k, v in builds.items())
    latency = ("p99 is the median of separately measured batch p99s (16 requests for "
               "plaintext and JSON, one for health). " if "latency_client" in env
               else "HTTP cells also include median p99 latency. ")
    rows = ["# Aligned Native", "",
            f"Source: `{env['revision']}`. {summary['rounds']} measured rounds, "
            f"{summary['count']} samples. Two warmups discarded. No outlier removal.", "",
            "Median ± MAD in ms or requests/s; parenthesized values are speedups vs C++. "
            + latency + "IQR and range are in summary.json.", "",
            f"| Case | Unit | {heading} |", "|---|---|" + "---:|" * len(builds)]
    for case, group in summary["results"].items():
        metric = group["metric"]
        scale = 1000 if metric == "wall_s" else 1
        line = [case, "ms" if scale == 1000 else "req/s"]
        for name in builds:
            scores = group["variants"][name]
            data = scores[metric]
            value = f"{data['median']*scale:.2f} ± {data['mad']*scale:.2f} ({scores['speedup']:.2f}×)"
            if "p99_us" in scores:
                value += f", p99 {scores['p99_us']['median']:.1f} µs"
            line.append(value)
        rows.append("| " + " | ".join(line) + " |")
    rows.extend(["", "Build cost and size (one release binary per configuration):", "",
                 "| Build | Clean s | One-file rebuild s | Stripped B | .text B |",
                 "|---|---:|---:|---:|---:|"])
    for name, r in builds.items():
        rows.append(f"| {name} | {r['clean_s']:.3f} | {r['incremental_s']:.3f} | "
                    f"{r['stripped_bytes']} | {r['text_bytes']} |")
    return "\n".join(rows) + "\n"
