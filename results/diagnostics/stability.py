"""Explain probe, tail and startup flags using the available raw series."""
import argparse
from collections import Counter, defaultdict
from contextlib import redirect_stdout
import csv
from pathlib import Path
from statistics import quantiles
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from harness.report import PAIRED, POLICY, center_gap, distribution, variable
from harness.verify_results import verify


def series(metric, side, values, cpu=None):
    p20, _, _, p80 = quantiles(values, n=5, method="inclusive")
    dist = distribution(values)
    if metric == "p99_us":
        flag = "tail" if variable(values, width=.20, spread=.10) else ""
    elif metric == "probe_ns":
        flag = "probe" if variable(values) else ""
    else:
        flag = "startup" if dist["median"] < .005 else ""
    return dict(metric=metric, side=side, cpu=cpu, count=len(values), median=dist["median"],
                center_gap=center_gap(values), p20=p20, p80=p80, width=p80 / p20 - 1,
                relative_iqr=dist["iqr"] / dist["median"], observed_flag=flag)


def breakdown(reference, candidate):
    # In v1, only serial file cases have a probe, collected on CPU 2.
    if "probe_ns" in reference[0]:
        def probes(r):
            return r.get("probe_cpus_ns", {"2": r["probe_ns"]})

        for cpu in sorted(probes(reference[0])):
            left = [probes(r)[cpu] for r in reference]
            right = [probes(r)[cpu] for r in candidate]
            yield series("probe_ns", "cpp", left, cpu)
            yield series("probe_ns", "candidate", right, cpu)
            yield series("probe_ns", "pooled", left + right, cpu)
    metric = "p99_us" if "rps" in reference[0] else "wall_s"
    for side, rows in (("cpp", reference), ("candidate", candidate)):
        yield series(metric, side, [r[metric] for r in rows])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    with redirect_stdout(sys.stderr):
        env, summary, samples = verify(args.directory, include_samples=True)
    if env.get("comparison") not in PAIRED:
        parser.error("expected a paired receipt")
    grouped = defaultdict(list)
    for row in samples:
        grouped[row["case"], row["variant"]].append(row)
    writer = None
    total = withheld = missing = additional = 0
    counts = Counter()
    for case, group in summary["results"].items():
        for name, scores in group["variants"].items():
            if name == "cpp":
                continue
            rows = list(breakdown(grouped[case, "cpp"], grouped[case, name]))
            flags = {r["observed_flag"] for r in rows if r["observed_flag"]}
            if env["comparison"] == POLICY and flags != set(scores["flags"]) & {"probe", "tail", "startup"}:
                raise ValueError(f"flags differ for {case} {name}")
            counts.update(sorted(flags))
            total += 1
            withheld += bool(scores["flags"])
            additional += bool(flags and not scores["flags"])
            missing += not any(r["metric"] == "probe_ns" for r in rows)
            for record in rows:
                row = dict(case=case, variant=name, published_flags=",".join(scores["flags"]), **record)
                if writer is None:
                    writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
    print(f"{total} comparisons; {withheld} originally withheld; {additional} additional known exclusions; "
          f"{missing} missing probe series; overlapping flags: {dict(counts)}", file=sys.stderr)


if __name__ == "__main__":
    main()
