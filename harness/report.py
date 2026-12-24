"""Pure schedule and aggregation logic; all outliers remain in the sample file."""
from collections import defaultdict
import statistics as stats
import math


POLICY = "paired-v1"


def orders(names, rounds, *, paired=False):
    if rounds % len(names):
        raise ValueError("rounds must be a multiple of the number of variants")
    for i in range(rounds):
        # Rotate one position per round. Reverse alternate cycles for carryover.
        group = names if (i // len(names)) % 2 == 0 else names[::-1]
        k = i % len(names)
        if paired:
            # Williams rows: cyclically relabel 0,1,-1,2,-2,..., then mirror
            # the next cycle. Every pair of builds can be consecutive.
            offsets = [0] + [(j + 1) // 2 if j % 2 else -(j // 2) for j in range(1, len(names))]
            order = [names[(k + j) % len(names)] for j in offsets]
            yield order if (i // len(names)) % 2 == 0 else order[::-1]
        else:
            yield group[k:] + group[:k]


def distribution(values):
    if not all(math.isfinite(x) and x >= 0 for x in values):
        raise ValueError("invalid metric")
    median = stats.median(values)
    q1, _, q3 = stats.quantiles(values, n=4, method="inclusive")
    return dict(median=median, mad=stats.median(abs(x - median) for x in values),
                iqr=q3 - q1, min=min(values), max=max(values))


def bfs_schedule(names):
    modes = ["decode", "1t", "1tx8", "4t", "4tx8"]
    for i, variants in enumerate(orders(names, len(names), paired=True)):
        for variant in variants:
            k = i % len(modes)
            yield i, variant, modes[k:] + modes[:k]


def bfs_costs(rows, names):
    """Estimate one additional four-root traversal, with no repeated read or decode."""
    costs = {name: defaultdict(list) for name in names}
    for row, (i, name, order) in zip(rows, bfs_schedule(names), strict=True):
        observed = row["measurements"]
        if ((row["round"], row["variant"]) != (i, name) or
                [m["mode"] for m in observed] != order):
            raise ValueError("invalid BFS diagnostic schedule")
        ms = {m["mode"]: m["wall_s"] * 1000 for m in observed}
        if any(not math.isfinite(x) or x <= 0 for x in ms.values()):
            raise ValueError("invalid BFS diagnostic time")
        costs[name]["decode"].append(ms["decode"])
        for mode in ("1t", "4t"):
            costs[name][mode].append((ms[mode + "x8"] - ms[mode]) / 7)
    return {name: {mode: stats.median(values) for mode, values in modes.items()}
            for name, modes in costs.items()}


def center_gap(values):
    """Largest relative gap with at least one fifth of observations on each side."""
    ordered = sorted(values)
    bound = math.ceil(len(values) / 5)
    return max((ordered[i] / ordered[i - 1] - 1 for i in range(bound, len(values) - bound + 1)
                if ordered[i - 1] > 0), default=0)


def at_least(value, threshold):
    # Subtracting quartiles or ratios can round an exact cutoff down by an ulp.
    return value >= threshold or math.isclose(value, threshold, abs_tol=1e-14, rel_tol=0)


def compare(rows, baseline, metric):
    """Pair by round, after validating the complete position-balanced schedule."""
    a = [r[metric] for r in baseline]
    b = [r[metric] for r in rows]
    if min(a + b) <= 0:
        raise ValueError("zero throughput or elapsed time")
    ratios = [v / ref if metric == "rps" else ref / v for ref, v in zip(a, b)]
    paired = distribution(ratios)
    raw = stats.median(b) / stats.median(a)
    if metric == "wall_s":
        raw = 1 / raw
    gap = max(center_gap(a), center_gap(b))
    flags = []
    if at_least(gap, .08):
        flags.append("split")
    if at_least(paired["iqr"] / paired["median"], .10):
        flags.append("spread")
    if at_least(abs(raw / paired["median"] - 1), .05):
        flags.append("drift")
    if "probe_ns" in rows[0]:
        left = [r["probe_ns"] for r in baseline]
        right = [r["probe_ns"] for r in rows]
        if min(left + right) <= 0:
            raise ValueError("invalid speed sentinel")
        if at_least(max(center_gap(left), center_gap(right), center_gap(left + right)), .08):
            flags.append("probe")
    if metric == "rps" and not rows[0]["case"].startswith("http/health/"):
        if any(stats.median(r["client_cores"] for r in side) >= 3.6 for side in (baseline, rows)):
            flags.append("client")
        workers = 4 if rows[0]["case"].endswith("/4w") else 1
        if any(stats.median(r["server_cores"] for r in side) < .95 * workers for side in (baseline, rows)):
            flags.append("load")
    return dict(paired=paired, ratio_of_medians=raw, center_gap=gap, flags=flags)


def summarize(samples, cases, names, rounds, *, paired=False):
    groups = defaultdict(list)
    slots = []
    for row in samples:
        groups[row["case"], row["variant"]].append(row)
        slots.append((row["case"], row["round"], row["position"], row["variant"]))
    expected = [(c, i, pos, v) for c in cases
                       for i, order in enumerate(orders(names, rounds, paired=paired))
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
        if paired and (metric == "rps") != case.startswith("http/"):
            raise ValueError(f"wrong timing metric for {case}")
        baseline = variants["cpp"][metric]["median"]
        for name, scores in variants.items():
            if paired:
                scores.update(compare(groups[case, name], groups[case, "cpp"], metric))
                scores["speedup"] = None if scores["flags"] else scores["paired"]["median"]
                continue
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
    if env.get("comparison") == POLICY:
        rows[4:4] = ["Ratios use the median of same-round comparisons. A flagged cell shows "
                     "no ratio: split = separated timings; spread = noisy pairs; drift = "
                     "ratios disagree; probe = variable core speed; client = high client CPU; "
                     "load = low server CPU. "
                     "See SPEC/rules.md for thresholds. All observations are retained.", ""]
    for case, group in summary["results"].items():
        metric = group["metric"]
        scale = 1000 if metric == "wall_s" else 1
        line = [case, "ms" if scale == 1000 else "req/s"]
        for name in builds:
            scores = group["variants"][name]
            data = scores[metric]
            ratio = (", ".join(scores["flags"]) if scores.get("flags") else f"{scores['speedup']:.2f}×")
            value = f"{data['median']*scale:.2f} ± {data['mad']*scale:.2f} ({ratio})"
            if "p99_us" in scores:
                value += f", p99 {scores['p99_us']['median']:.1f} µs"
            line.append(value)
        rows.append("| " + " | ".join(line) + " |")
    if env.get("comparison") == POLICY and "latency_client" in env:
        rows.extend(["", "HTTP CPU use in cores (median server / client). Server CPU includes setup and "
                     "teardown and is divided by client wall time. Client CPU covers the two-second "
                     "throughput window. Health uses one connection, even with four listeners.", "",
                     f"| Case | {heading} |", "|---|" + "---:|" * len(builds)])
        for case, group in summary["results"].items():
            if group["metric"] == "rps":
                cells = []
                for name in builds:
                    scores = group["variants"][name]
                    cells.append(f"{scores['server_cores']['median']:.2f} / {scores['client_cores']['median']:.2f}")
                rows.append("| " + " | ".join([case, *cells]) + " |")
    if "bfs_diagnostics" in env:
        costs = bfs_costs(env["bfs_diagnostics"], sorted(builds))
        rows.extend(["", "BFS diagnostic (ms, unscored). Decode includes launch and one input read. "
                     "Each traversal column is the median of (eight passes − one pass) / 7 "
                     "for all four roots, including per-root allocation and output. "
                     "These estimates are not additive components of the scored times.", "",
                     "| Build | Read + decode | Extra pass 1t | Extra pass 4t |",
                     "|---|---:|---:|---:|"])
        for name in builds:
            c = costs[name]
            rows.append(f"| {name} | {c['decode']:.2f} | {c['1t']:.2f} | {c['4t']:.2f} |")
    rows.extend(["", "Build cost and size (one release binary per configuration):", "",
                 "| Build | Clean s | One-file rebuild s | Stripped B | .text B |",
                 "|---|---:|---:|---:|---:|"])
    for name, r in builds.items():
        rows.append(f"| {name} | {r['clean_s']:.3f} | {r['incremental_s']:.3f} | "
                    f"{r['stripped_bytes']} | {r['text_bytes']} |")
    return "\n".join(rows) + "\n"
