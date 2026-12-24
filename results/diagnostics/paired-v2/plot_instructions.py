"""Visualize the independent user-mode profiles. Requires matplotlib."""
import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

from compare import HERE, changes, load

INK, SUB = "#132c3c", "#466172"
BUILDS = {"blood": "Blood", "cpp": "C++", "rust": "Rust", "zig-safe": "Zig Safe", "zig-fast": "Zig Fast"}


def main():
    meta, rows, profiles = load()
    delta = {(r["case"], r["variant"]): r["candidate_instructions"] / r["base_instructions"] - 1
             for r in changes(meta, rows, profiles)}
    cases = meta["cases"]
    colors = LinearSegmentedColormap.from_list("change", ["#005e76", "#f4f7f8", "#9d3816"])
    plt.rcParams.update({"text.color": INK, "font.size": 11})
    fig = plt.figure(figsize=(11, 13.4), dpi=150)
    fig.text(.043, .949, "Change in retired instructions", fontsize=20, weight="bold")
    fig.text(.044, .922, "Per build, e4a77db → 2e12c63   /   One separate profile on each side   /   User mode", color=SUB)
    ax = fig.add_axes([.358, .084, .60, .779])
    ax.set_axis_off()
    ax.set(xlim=(0, 5), ylim=(len(cases), 0))
    ax.text(-2.6, -.72, "Case", weight="bold")
    for x, name in enumerate(BUILDS.values()):
        ax.text(x + .5, -.72, name, ha="center", weight="bold")
    for y, case in enumerate(cases):
        group = case.split("/")[0]
        if y and cases[y-1].split("/")[0] != group:
            ax.plot([-2.6, 5], [y, y], color="#aec0c9", lw=1.05, clip_on=False)
        ax.text(-2.6, y+.5, case, va="center", fontsize=10.5)
        for x, variant in enumerate(BUILDS):
            d = delta[case, variant]
            shade = colors(.5 + d / .6)
            ax.add_patch(plt.Rectangle((x, y), 1, 1, fc=shade, ec="white", lw=1))
            text = f"{d:+.1%}".replace("-", "−") if abs(d) >= .0005 else "0.0%"
            ax.text(x+.5, y+.5, text, ha="center", va="center",
                    color="white" if abs(d) > .183 else INK, weight="bold" if abs(d) >= .10 else "normal")
    fig.text(.044, .049, "Files: complete command. HTTP: server instructions per request, including the drain.", color=SUB)
    fig.text(.044, .025, "Blue = fewer, orange = more. Color saturates at ±30%. Counts do not measure elapsed time.",
             color=SUB)
    fig.savefig(HERE / "instructions.png")


if __name__ == "__main__":
    main()
