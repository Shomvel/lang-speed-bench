#!/usr/bin/env python3
"""Draw GitHub-friendly SVG charts from one verified Aligned Native run."""
import argparse
from collections import defaultdict
from itertools import groupby
import math
from pathlib import Path
import sys
from xml.etree import ElementTree as et

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness.export import rotations
from harness.verify_results import verify

LABELS = {"cpp": "C++", "rust": "Rust", "blood": "Blood",
          "zig-safe": "Zig Safe", "zig-fast": "Zig Fast"}
INK, MUTED = "#112b40", "#49647a"
WIDTH = 1040


def text(parent, x, y, value, size=17, color=INK, anchor="start", weight=400):
    et.SubElement(parent, "text", x=f"{x:g}", y=str(y), fill=color, **{
        "font-size": str(size), "font-weight": str(weight), "text-anchor": anchor
    }).text = str(value)


def rect(parent, x, y, w, h, fill, radius=4):
    return et.SubElement(parent, "rect", x=f"{x:g}", y=str(y), width=f"{w:.2f}",
                         height=str(h), rx=str(radius), fill=fill)


def canvas(env, summary, height, title, subtitle):
    svg = et.Element("svg", xmlns="http://www.w3.org/2000/svg",
                     viewBox=f"0 0 {WIDTH} {height}", width=str(WIDTH), height=str(height),
                     role="img", **{"font-family": "Arial, Helvetica, sans-serif"})
    et.SubElement(svg, "title").text = title
    et.SubElement(svg, "desc").text = subtitle
    rect(svg, 0, 0, WIDTH, height, "#ffffff", 0)
    rect(svg, 26, 24, 6, 33, "#008276", 3)
    text(svg, 46, 51, title, 29, weight=700)
    text(svg, 1014, 48, f"{env['revision'][:7]}   /   {summary['rounds']} rounds",
         17, MUTED, "end")
    text(svg, 26, 85, subtitle, 18, MUTED)
    return svg


def speed_chart(env, summary, names, crossings):
    cases = summary["results"]
    colors = {"cpp": "#63788c", "rust": "#c15425", "blood": "#a13d73",
              "zig-safe": "#2866ac", "zig-fast": "#008273"}
    maximum = max(case["variants"][v]["speedup"] for case in cases.values() for v in names)
    unit = 292 / max(1, math.ceil(maximum * 2) / 2)
    panel = 53 + 23 * len(names)
    svg = canvas(env, summary, 120 + panel * ((len(cases)+1)//2),
                 "Speed relative to C++",
                 "Line: C++ (1×). Higher is faster.   *  Crossed 1× between cycles.   •  MAD above 5% of median.")
    for i, (case, result) in enumerate(cases.items()):
        x, y = 26 + 506 * (i % 2), 108 + panel * (i // 2)
        rect(svg, x, y, 482, 1, "#d5e1ea", 0)
        text(svg, x, y+25, case, 19, weight=700)
        start = x + 84
        for j, name in enumerate(names):
            row = result["variants"][name]
            speed = row["speedup"]
            metric = row[result["metric"]]
            label = f"{speed:.2f}×"
            if (case, name) in crossings:
                label += " *"
            if metric["mad"] > .05*metric["median"]:
                label += " •"
            top = y + 38 + 23*j
            text(svg, x, top+13, LABELS.get(name, name), 16)
            rect(svg, start, top, unit*speed, 14, colors.get(name, MUTED), 0)
            text(svg, start+305, top+13, label, 17, weight=600)
        rect(svg, start+unit-1, y+33, 2, 23*len(names), INK, 0)
    return svg


def memory_chart(env, summary, names):
    cases = summary["results"]
    groups = [(name, list(rows)) for name, rows in groupby(cases, lambda k: k.split("/")[0])]
    height = 167 + 32*len(cases) + 10*len(groups)
    title = "Median peak memory  /  MiB"
    subtitle = "Bars share a scale within each row. Worker peaks are summed before taking the median."
    svg = canvas(env, summary, height, title, subtitle)
    step = 694 / len(names)
    text(svg, 26, 125, "CASE", 15, MUTED, weight=700)
    for i, name in enumerate(names):
        text(svg, 318+(i+.5)*step, 125, LABELS.get(name, name), 18, weight=700, anchor="middle")
    y = 132
    for _, rows in groups:
        y += 10
        for case in rows:
            result = cases[case]
            values = result["variants"]
            text(svg, 26, y+21, case, 17)
            peaks = {v: values[v]["peak_rss_kib"]["median"]/1024 for v in names}
            ceiling = max(peaks.values()) or 1
            for i, name in enumerate(names):
                x = 320 + i*step
                rect(svg, x, y, step-4, 29, "#f0f5f8")
                rect(svg, x, y, (step-4)*peaks[name]/ceiling, 29, "#afdbed")
                text(svg, x+(step-4)/2, y+21, f"{peaks[name]:,.1f}", 17, INK, "middle", 600)
            y += 32
    return svg


def builds(env, summary, names):
    svg = canvas(env, summary, 162 + 52*len(names), "Build cost and executable size",
                 "One observation per build. Each column starts at zero and uses its own scale.")
    fields = [("clean_s", "Clean · s"), ("incremental_s", "Rebuild · s"),
              ("stripped_bytes", "Stripped · KiB"), ("text_bytes", ".text · KiB")]
    for i, name in enumerate(names):
        text(svg, 26, 160+i*52, LABELS.get(name, name), 18, weight=600)
    for j, (key, label) in enumerate(fields):
        x = 158 + 218*j
        text(svg, x, 122, label, 17, MUTED, weight=600)
        values = [env["builds"][v][key] for v in names]
        for i, val in enumerate(values):
            y = 160 + i*52
            rect(svg, x, y-10, 127, 9, "#e8eff4")
            rect(svg, x, y-10, 127*val/(max(values) or 1), 9, "#08796d" if j < 2 else "#33669b")
            number = f"{val/1024:.1f}" if key.endswith("_bytes") else f"{val:.2f}"
            text(svg, x+197, y, number, 17, anchor="end")
    return svg


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--git", action="store_true", help="also check historical Git sources")
    parser.add_argument("--check", action="store_true", help="fail if SVG files are missing or stale")
    args = parser.parse_args()
    env, summary, samples = verify(args.run, git=args.git, include_samples=True)
    names = env.get("columns", list(env["builds"]))
    if not all("peak_rss_kib" in row for row in samples):
        parser.error("choose a run with native peak memory accounting")
    ratios = defaultdict(list)
    for r in rotations(summary, samples):
        ratios[r["case"], r["variant"]].append(r["speedup_vs_cpp"])
    crossings = {k for k, vals in ratios.items() if min(vals) < 1 < max(vals)}
    figures = {"speed": speed_chart(env, summary, names, crossings),
               "memory": memory_chart(env, summary, names),
               "builds": builds(env, summary, names)}
    if not args.check:
        args.output.mkdir(parents=True, exist_ok=True)
    for key, svg in figures.items():
        path = args.output / (key + ".svg")
        et.indent(svg)
        data = et.tostring(svg, encoding="utf-8") + b"\n"
        if args.check:
            if not path.is_file() or path.read_bytes() != data:
                parser.error(f"missing or stale chart: {path}")
        else:
            path.write_bytes(data)
        print(path)


if __name__ == "__main__":
    main()
