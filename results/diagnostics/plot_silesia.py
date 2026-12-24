"""Render the v1 Silesia example. Requires matplotlib; no new workload runs."""
import hashlib
import json
from pathlib import Path
from statistics import quantiles

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FormatStrFormatter

HERE = Path(__file__).resolve().parent
RUN = HERE.parent / "20261224-linux-x86_64-v3-paired-v1"
INK, SUB, RULE = "#132c3c", "#466172", "#dae4e9"
NAMES = (("cpp", "C++", "#0a6387", "o"), ("zig-fast", "Zig Fast", "#b74718", "s"))


def main():
    data = (RUN / "samples.jsonl").read_bytes()
    if f"{hashlib.sha256(data).hexdigest()}  samples.jsonl" not in (RUN / "SHA256SUMS").read_text().splitlines():
        raise ValueError("v1 samples differ from the receipt")
    rows = [r for line in data.splitlines()
            if (r := json.loads(line))["case"] == "zlib/silesia"]
    if len(rows) != 125:
        raise ValueError("expected the full v1 Silesia series")
    plt.rcParams.update({"font.size": 11, "text.color": INK, "axes.labelcolor": SUB,
                         "xtick.color": SUB, "ytick.color": SUB, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.spines.left": False,
                         "axes.edgecolor": RULE, "axes.linewidth": 1})
    fig = plt.figure(figsize=(12, 5.2), dpi=160)
    fig.text(.048, .898, "Silesia: large variation, no single 8% step", fontsize=20, weight="bold")
    fig.text(.048, .825, "CPU 2  /  fixed-work probe after each file command  /  paired v1, 25 rounds", color=SUB)
    left, right = [fig.add_axes([x, .226, .388, .455]) for x in (.095, .579)]
    for ax, name, label in [(left, "In run order", "Round"), (right, "The same samples, sorted", "Rank within build")]:
        ax.set_title(name, loc="left", weight="bold", pad=15, fontsize=13)
        ax.grid(axis="y", color=RULE, linewidth=.8)
        ax.set_axisbelow(True)
        ax.set(xlim=(.5, 25.5), ylim=(1.32, 1.8), xlabel=label, xticks=[1, 5, 10, 15, 20, 25],
               yticks=[1.35, 1.45, 1.55, 1.65, 1.75])
        ax.yaxis.set_major_formatter(FormatStrFormatter("%.2f"))
        ax.tick_params(length=0, pad=6)
    left.set_ylabel("Probe CPU time (ms)", labelpad=7)
    handles, spans, steps = [], [], []
    for code, name, color, marker in NAMES:
        series = [r for r in rows if r["variant"] == code]
        if [r["round"] for r in series] != list(range(25)):
            raise ValueError(code)
        times = [r["probe_ns"] / 1e6 for r in series]
        for ax, vals in [(left, times), (right, sorted(times))]:
            ax.plot(range(1, 26), vals, color=color, marker=marker, markersize=4.6,
                    markeredgecolor="white", markeredgewidth=.65, linewidth=1.6)
        handles.append(Line2D([], [], color=color, label=name, marker=marker, markersize=5, lw=1.7))
        lo, _, _, hi = quantiles(times, n=5, method="inclusive")
        spans.append(hi / lo - 1)
        ordered = sorted(times)
        for i in range(5, 21):
            a, b = ordered[i-1:i+1]
            steps.append((b / a - 1, name, i + .5, (a + b) / 2))
    right.axvspan(5.8, 20.2, color="#eaf2ed", zorder=-2)
    right.text(6.45, 1.74, "P20 to P80", fontsize=10, weight="bold", color=SUB)
    gap, name, rank, middle = max(steps)
    right.annotate(f"Largest central step\n{gap:.2%} in {name}", (rank, middle), (16.2, 1.402),
                   arrowprops=dict(arrowstyle="->", color=SUB), color=INK, fontsize=9.5,
                   ha="left", va="center")
    fig.legend(handles=handles, frameon=False, loc="upper right", bbox_to_anchor=(.974, .953), ncol=2)
    fig.text(.048, .038, f"P80 / P20 − 1:  C++ {spans[0]:.2%}   ·   Zig Fast {spans[1]:.2%}.    "
             "Both exceed the v2 limit of 8%.", color=INK, fontsize=11.5, weight="bold")
    fig.savefig(HERE / "silesia.png")


if __name__ == "__main__":
    main()
