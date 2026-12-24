"""Describe sensitivity to the last cycle and to each five-round block; no rescoring."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from harness.report import POLICY
from harness.verify_results import verify


def sensitivity(summary, samples):
    by_cell = defaultdict(list)
    for row in samples:
        metric = summary["results"][row["case"]]["metric"]
        by_cell[row["case"], row["variant"]].append(row[metric])

    for case, group in summary["results"].items():
        baseline = by_cell[case, "cpp"]
        for name, result in group["variants"].items():
            if name == "cpp":
                continue
            pairs = zip(baseline, by_cell[case, name], strict=True)
            ratios = [b / a if group["metric"] == "rps" else a / b for a, b in pairs]
            full = median(ratios)
            # A full forward/reverse pair spans ten rounds. Drop the final
            # unpaired cycle to compare 15 with 10, or 25 with 20 rounds.
            balanced = median(ratios[:-5])
            starts = range(0, len(ratios), 5)
            blocks = [median(ratios[i:i + 5]) for i in starts]
            reduced = [median(ratios[:i] + ratios[i + 5:]) for i in starts]
            yield case, name, result["flags"], {
                "balanced_flip": min(full, balanced) < 1 < max(full, balanced),
                "blocks_straddle": min(blocks) < 1 < max(blocks),
                "omissions_straddle": min(reduced) < 1 < max(reduced),
                "omission_shift_5pct": any(abs(r / full - 1) >= .05 for r in reduced),
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="one paired-v1 receipt directory")
    args = parser.parse_args()
    env, summary, samples = verify(args.directory, include_samples=True)
    if env.get("comparison") != POLICY:
        parser.error("this diagnostic requires paired-v1 samples")
    flags, public, held = Counter(), Counter(), Counter()
    for case, name, reasons, stats in sensitivity(summary, samples):
        flags.update(reasons)
        totals = held if reasons else public
        totals["comparisons"] += 1
        totals.update(stats)
        if not reasons and any(stats.values()):
            print(case, name, *(key for key, observed in stats.items() if observed))
    print("Reportable:", dict(public))
    print("Withheld:", dict(held))
    print("Flags (overlap allowed):", dict(flags))


if __name__ == "__main__":
    main()
