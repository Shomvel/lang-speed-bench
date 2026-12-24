"""Show which v1 comparisons hit new limits, using only observations that exist."""
from collections import Counter, defaultdict
import csv
from pathlib import Path
from statistics import median, quantiles
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from harness.report import V1, center_gap, distribution, variable
from harness.verify_results import verify


def comparisons(summary, samples):
    grouped = defaultdict(list)
    for sample in samples:
        grouped[sample["case"], sample["variant"]].append(sample)
    for case, group in summary["results"].items():
        for name, scores in group["variants"].items():
            if name == "cpp":
                continue
            reference, candidate = grouped[case, "cpp"], grouped[case, name]
            flags = []
            data = dict(case=case, variant=name, v1_flags=",".join(scores["flags"]),
                        probes="observed" if "probe_ns" in reference[0] else "unavailable")
            if data["probes"] == "observed":
                left = [r["probe_ns"] for r in reference]
                right = [r["probe_ns"] for r in candidate]
                for key, values in [("cpp", left), ("candidate", right), ("pooled", left + right)]:
                    p20, _, _, p80 = quantiles(values, n=5, method="inclusive")
                    dist = distribution(values)
                    data[key + "_center_gap"] = center_gap(values)
                    data[key + "_width"] = p80 / p20 - 1
                    data[key + "_relative_iqr"] = dist["iqr"] / dist["median"]
                if any(variable(values) for values in (left, right, left + right)):
                    flags.append("probe")
            if group["metric"] == "rps":
                if any(variable([r["p99_us"] for r in rows], width=.20, spread=.10)
                       for rows in (reference, candidate)):
                    flags.append("tail")
            elif min(median(r["wall_s"] for r in rows) for rows in (reference, candidate)) < .005:
                flags.append("startup")
            yield dict(data, observed_flags=",".join(flags),
                       newly_flagged=bool(flags and not scores["flags"]))


def main():
    from contextlib import redirect_stdout

    with redirect_stdout(sys.stderr):
        env, summary, samples = verify(ROOT / "results/20261224-linux-x86_64-v3-paired-v1",
                                       include_samples=True)
    if env["comparison"] != V1:
        raise ValueError("expected the published v1 run")
    rows = list(comparisons(summary, samples))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(dict.fromkeys(k for r in rows for k in r)),
                            lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    flags = Counter(flag for r in rows for flag in r["observed_flags"].split(",") if flag)
    print(f"{len(rows)} comparisons; {sum(bool(r['v1_flags']) for r in rows)} withheld in v1; "
          f"{sum(r['newly_flagged'] for r in rows)} additional known exclusions; "
          f"{sum(r['probes'] == 'unavailable' for r in rows)} missing probe series; "
          f"overlapping flags: {dict(flags)}", file=sys.stderr)


if __name__ == "__main__":
    main()
