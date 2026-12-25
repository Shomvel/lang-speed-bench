"""Pure schedule and aggregation logic; all outliers remain in the sample file."""
from collections import defaultdict
import statistics as stats
import math


V1 = "paired-v1"
POLICY = "paired-v2"
RUNTIME = "runtime-v1"
MODERN = (POLICY, RUNTIME)
PAIRED = (V1, *MODERN)
BFS_ROUNDS = 15


def bfs_rounds(names):
    return 3 * len(names)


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


def bfs_schedule(names, rounds=None):
    modes = ["decode", "1t", "1tx8", "4t", "4tx8"]
    for i, variants in enumerate(orders(names, rounds or len(names), paired=True)):
        for variant in variants:
            k = i % len(modes)
            yield i, variant, modes[k:] + modes[:k]


def bfs_series(rows, names, rounds=None):
    data = {name: defaultdict(list) for name in names}
    for row, (i, name, order) in zip(rows, bfs_schedule(names, rounds), strict=True):
        observed = row["measurements"]
        if ((row["round"], row["variant"]) != (i, name) or
                [m["mode"] for m in observed] != order):
            raise ValueError("invalid BFS diagnostic schedule")
        for m in observed:
            if not math.isfinite(m["wall_s"]) or m["wall_s"] <= 0:
                raise ValueError("invalid BFS diagnostic time")
            data[name][m["mode"]].append(m)
    return data


def bfs_times(series):
    return [m["wall_s"] * 1000 for m in series]


def bfs_costs(rows, names):
    """Historical five-round estimates (paired-v1)."""
    costs = {}
    for name, modes in bfs_series(rows, names).items():
        costs[name] = dict(decode=stats.median(bfs_times(modes["decode"])))
        for mode in ("1t", "4t"):
            pairs = zip(bfs_times(modes[mode + "x8"]), bfs_times(modes[mode]), strict=True)
            costs[name][mode] = stats.median((a - b) / 7 for a, b in pairs)
    return costs


def bfs_summary(rows, names, summary):
    """Keep raw samples, but withhold estimates across unstable timing regimes."""
    results = {}
    for name, modes in bfs_series(rows, names, bfs_rounds(names)).items():
        results[name] = {}
        for mode in ("decode", "1t", "4t"):
            series = [modes[mode]]
            flags = []
            values = bfs_times(series[0])
            if mode == "decode":
                full = summary["results"]["bfs/rmat20-1t"]["variants"][name]
                if stats.median(values) >= 1000 * full["wall_s"]["median"]:
                    flags.append("drift")
            else:
                scored = summary["results"]["bfs/rmat20-" + mode]["variants"][name]
                if at_least(abs(stats.median(values) / (1000 * scored["wall_s"]["median"]) - 1), .08):
                    flags.append("drift")
                series.append(modes[mode + "x8"])
                values = [(a - b) / 7 for a, b in zip(bfs_times(series[1]), values, strict=True)]
            if unstable_probes(*series):
                flags.append("probe")
            timings = [bfs_times(s) for s in series] if mode != "decode" else []
            if min(values) <= 0 or any(variable(ts, width=.20, spread=.10) for ts in [values, *timings]):
                flags.append("spread")
            results[name][mode] = dict(median_ms=stats.median(values), flags=flags)
    return results


def center_gap(values):
    """Largest relative gap with at least one fifth of observations on each side."""
    ordered = sorted(values)
    bound = math.ceil(len(values) / 5)
    return max((ordered[i] / ordered[i - 1] - 1 for i in range(bound, len(values) - bound + 1)
                if ordered[i - 1] > 0), default=0)


def at_least(value, threshold):
    # Subtracting quartiles or ratios can round an exact cutoff down by an ulp.
    return value >= threshold or math.isclose(value, threshold, abs_tol=1e-14, rel_tol=0)


def variable(values, *, width=.08, spread=.05):
    """A central step or sustained variation, including smooth transitions."""
    if any(type(x) not in (int, float) or not math.isfinite(x) or x <= 0 for x in values):
        raise ValueError("invalid stability series")
    lo, _, _, hi = stats.quantiles(values, n=5, method="inclusive")
    dist = distribution(values)
    return (at_least(center_gap(values), .08) or at_least(hi / lo - 1, width)
            or at_least(dist["iqr"] / dist["median"], spread))


def unstable_probes(*groups):
    # Check each guest CPU separately. A slow lane can disappear in
    # the median of four, and different lanes need not run at the same speed.
    for cpu in groups[0][0]["probe_cpus_ns"]:
        series = [[row["probe_cpus_ns"][cpu] for row in group] for group in groups]
        if any(variable(values) for values in series) or (
                len(series) > 1 and variable([t for values in series for t in values])):
            return True
    return False


def compare(rows, baseline, metric, *, policy=POLICY):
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
    if policy in MODERN:
        if unstable_probes(baseline, rows):
            flags.append("probe")
        if metric == "rps":
            if any(variable([r["p99_us"] for r in side], width=.20, spread=.10)
                   for side in (baseline, rows)):
                flags.append("tail")
        elif min(stats.median(a), stats.median(b)) < .005:
            flags.append("startup")
    elif "probe_ns" in rows[0]:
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


def summarize(samples, cases, names, rounds, *, policy=None):
    if policy is not None and policy not in PAIRED:
        raise ValueError("unknown comparison policy")
    paired = policy in PAIRED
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
                scores.update(compare(groups[case, name], groups[case, "cpp"], metric, policy=policy))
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
    if env.get("comparison") == RUNTIME:
        rows[0] = "# Runtime comparison"
    if env.get("comparison") in PAIRED:
        extra = ("tail = unstable batch p99; startup = process median under 5 ms. "
                 if env["comparison"] in MODERN else "")
        rows[4:4] = ["Ratios use the median of same-round comparisons. A flagged cell shows "
                     "no ratio: split = separated timings; spread = noisy pairs; drift = "
                     "ratios disagree; probe = variable core speed; client = high client CPU; "
                     "load = low server CPU. " + extra +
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
    if env.get("comparison") in PAIRED and "latency_client" in env:
        window = ("Both CPU clocks cover the two-second throughput window. "
                  if env["comparison"] == RUNTIME else
                  "Server CPU includes setup and teardown and is divided by client wall time. "
                  "Client CPU covers the two-second throughput window. ")
        rows.extend(["", "HTTP CPU use in cores (median server / client). " + window +
                     "Health uses one connection, even with four listeners.", "",
                     f"| Case | {heading} |", "|---|" + "---:|" * len(builds)])
        for case, group in summary["results"].items():
            if group["metric"] == "rps":
                cells = []
                for name in builds:
                    scores = group["variants"][name]
                    cells.append(f"{scores['server_cores']['median']:.2f} / {scores['client_cores']['median']:.2f}")
                rows.append("| " + " | ".join([case, *cells]) + " |")
    if "bfs_diagnostics" in env:
        if env.get("comparison") in MODERN:
            rows.extend(["", f"BFS: two warmups, {bfs_rounds(builds)} diagnostic rounds. Flags replace unstable "
                         "estimates; drift includes disagreement with the scored block."])
            costs = {name: {mode: ", ".join(s["flags"]) or f"{s['median_ms']:.2f}"
                            for mode, s in modes.items()}
                     for name, modes in summary["bfs_diagnostics"].items()}
        else:
            costs = {name: {mode: f"{v:.2f}" for mode, v in modes.items()}
                     for name, modes in bfs_costs(env["bfs_diagnostics"], sorted(builds)).items()}
        rows.extend(["", "BFS diagnostic (ms, unscored). Decode includes launch and one input read. "
                     "Each traversal column is the median of (eight passes − one pass) / 7 "
                     "for all four roots, including per-root allocation and output. "
                     "These estimates are not additive components of the scored times.", "",
                     "| Build | Read + decode | Extra pass 1t | Extra pass 4t |",
                     "|---|---:|---:|---:|"])
        for name in builds:
            c = costs[name]
            rows.append(f"| {name} | {c['decode']} | {c['1t']} | {c['4t']} |")
    if env.get("comparison") == RUNTIME:
        rows.extend(runtime_build_table(builds))
        return "\n".join(rows) + "\n"
    if env.get("comparison") == POLICY:
        rows.extend(["", "Build budget: CPUs 0–7; up to eight C++ compiles before the link. "
                     "No DWARF debug sections in any measured executable."])
    rows.extend(["", "Build cost and size (one release binary per configuration):", "",
                 "| Build | Clean s | One-file rebuild s | Stripped B | .text B |",
                 "|---|---:|---:|---:|---:|"])
    for name, r in builds.items():
        rows.append(f"| {name} | {r['clean_s']:.3f} | {r['incremental_s']:.3f} | "
                    f"{r['stripped_bytes']} | {r['text_bytes']} |")
    return "\n".join(rows) + "\n"


ARTIFACT_FORMATS = {"js": "Node.js source", "js-bun": "Bun source",
                    "js-bun-aot": "Bun standalone", "java": "JAR", "go": "Go ELF"}


def runtime_build_table(builds, *, dev=False):
    def seconds(value):
        return "—" if value is None else f"{value:.3f}"

    rows = ["", "Build artifacts (bytes). Source and JAR sizes exclude their runtimes. "
            "Bun standalone includes its engine and precompiled bytecode; JIT remains enabled. "
            "Source runs have no compilation step.", ""]
    rows += ["| Build | Format | Clean s | " + ("" if dev else "Rebuild s | ") + "Artifact B |",
             "|---|---|---:|" + ("" if dev else "---:|") + "---:|"]
    for name, row in builds.items():
        rebuild = "" if dev else seconds(row["incremental_s"]) + " | "
        rows.append(f"| {name} | {ARTIFACT_FORMATS.get(name, 'ELF')} | {seconds(row['clean_s'])} | "
                    f"{rebuild}{row['bytes']} |")
    return rows


def dev_orders(names, rounds):
    """Simple rotated round schedule for arbitrary variant count and round count."""
    n = len(names)
    for i in range(rounds):
        k = i % n
        order = names[k:] + names[:k]
        yield order if (i // n) % 2 == 0 else order[::-1]


def _dev_distribution(values):
    if not values or not all(math.isfinite(x) and x >= 0 for x in values):
        raise ValueError("invalid metric")
    med = stats.median(values)
    mad = stats.median(abs(x - med) for x in values)
    iqr = (stats.quantiles(values, n=4, method="inclusive")[2]
           - stats.quantiles(values, n=4, method="inclusive")[0]) if len(values) >= 2 else 0.0
    return dict(median=med, mad=mad, iqr=iqr, min=min(values), max=max(values))


def summarize_dev(samples, cases, names, rounds):
    """Lightweight aggregation for --dev runs (arbitrary variants / rounds)."""
    groups = defaultdict(list)
    for row in samples:
        groups[row["case"], row["variant"]].append(row)
    result = {}
    ref = "cpp" if "cpp" in names else names[0]
    for case in cases:
        variants = {}
        for name in names:
            rows = groups[case, name]
            keys = [k for k, x in rows[0].items()
                    if k not in ("round", "position") and type(x) in (float, int)]
            variants[name] = {k: _dev_distribution([r[k] for r in rows]) for k in keys}
        metric = "rps" if "rps" in variants[ref] else "wall_s"
        baseline = variants[ref][metric]["median"]
        for scores in variants.values():
            value = scores[metric]["median"]
            scores["speedup"] = (value / baseline if metric == "rps" else baseline / value) if value and baseline else None
        result[case] = dict(metric=metric, reference=ref, variants=variants)
    return dict(mode="dev", rounds=rounds, count=len(samples), reference=ref, results=result)


def markdown_dev(summary, env):
    columns = env.get("columns", list(env["builds"]))
    builds = {k: env["builds"][k] for k in columns}
    ref = summary.get("reference", "cpp")
    heading = " | ".join(f"{k} [{v['safety']}]" for k, v in builds.items())
    rows = [
        "# Aligned Native [DEV — NOT FOR PUBLICATION]", "",
        f"Source: `{env['revision']}` (dev mode). {summary['rounds']} round(s), "
        f"{summary['count']} samples, {env.get('warmups', 0)} warmup(s). "
        f"Speedups relative to `{ref}`.", "",
        f"| Case | Unit | {heading} |",
        "|---|---|" + "---:|" * len(builds),
    ]
    for case, group in summary["results"].items():
        metric = group["metric"]
        scale = 1000 if metric == "wall_s" else 1
        line = [case, "ms" if scale == 1000 else "req/s"]
        for name in builds:
            scores = group["variants"][name]
            data = scores[metric]
            sp = f"{scores['speedup']:.2f}×" if scores.get("speedup") is not None else "n/a"
            cell = f"{data['median']*scale:.2f} ± {data['mad']*scale:.2f} ({sp})"
            if "p99_us" in scores:
                cell += f", p99 {scores['p99_us']['median']:.1f} µs"
            line.append(cell)
        rows.append("| " + " | ".join(line) + " |")
    if env.get("runtimes"):
        rows[0] = "# Runtime comparison [DEV — NOT FOR PUBLICATION]"
        rows.extend(runtime_build_table(builds, dev=True))
        return "\n".join(rows) + "\n"
    rows.extend(["", "Clean build & size:", "",
                 "| Build | Clean s | Stripped B | .text B |",
                 "|---|---:|---:|---:|"])
    for name, r in builds.items():
        rows.append(f"| {name} | {r['clean_s']:.3f} | {r['stripped_bytes']} | {r['text_bytes']} |")
    return "\n".join(rows) + "\n"


def workload_summary(summary, names, *, common=False):
    """Use the same cases across runtime columns; preserve legacy per-column summaries."""
    grouped = defaultdict(list)
    for case, group in summary["results"].items():
        grouped[case.split("/", 1)[0]].append((case, group))
    rows = []
    for slug, items in grouped.items():
        entry = dict(workload=slug, total_cases=len(items), variants={})
        valid = {case: {n: v["speedup"] for n, v in group["variants"].items()
                        if v.get("speedup") is not None and not v.get("flags")}
                 for case, group in items}
        if common:
            valid = {case: ratios for case, ratios in valid.items() if ratios.keys() >= set(names)}
            entry["common_cases"] = list(valid)
        for name in names:
            scored = [ratios[name] for ratios in valid.values() if name in ratios]
            geomean = math.exp(sum(math.log(x) for x in scored) / len(scored)) if scored else None
            entry["variants"][name] = dict(geomean=geomean, scored=len(scored),
                                           flagged=len(items) - len(scored), total=len(items))
        rows.append(entry)
    return rows
