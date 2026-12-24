#!/usr/bin/env python3
"""Generate clean, high-contrast SVG bar charts from verified Aligned Native receipts."""
import argparse
import math
from pathlib import Path
import sys
from xml.etree import ElementTree as et

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness import report
from harness.verify_results import verify

DEFAULT_RUN = ROOT / "results" / "20261224-linux-x86_64-v3-paired-v2"
DEFAULT_OUT = ROOT / "charts"

FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"

# Editorial, colorblind-conscious palette
PALETTE = {
    "cpp": "#475569",       # Slate (baseline reference)
    "zig-fast": "#0D9488",  # Teal
    "rust": "#EA580C",      # Terracotta / Rust orange
    "blood": "#BE185D",     # Crimson / Rose
    "zig-safe": "#2563EB",  # Cobalt blue
}
LABELS = {
    "cpp": "C++",
    "zig-fast": "Zig Fast",
    "rust": "Rust",
    "blood": "Blood",
    "zig-safe": "Zig Safe",
}
ORDER = ["cpp", "zig-fast", "rust", "blood", "zig-safe"]

INK = "#0F172A"
SUB = "#475569"
MUTED = "#64748B"
GRID = "#E2E8F0"
TRACK = "#F1F5F9"
BG = "#FFFFFF"
BORDER = "#CBD5E1"
FASTER_BG = "#F0FDF4"
ACCENT = "#0F766E"

WORKLOAD_META = {
    "mini-wasm": ("mini-wasm", "CoreMark · 172 MVP opcodes"),
    "raster2d": ("raster2d", "Ghostscript Tiger · 4×4 tiles"),
    "mini-sql": ("mini-sql", "TPC-H SF 0.1 · vectorized"),
    "cdcl-sat": ("cdcl-sat", "3col120_5_2 · 1st-UIP SAT"),
    "zlib": ("zlib", "Silesia + synthetic · 2 cases"),
    "bfs": ("bfs", "RMAT-20 1t · push/pull"),
    "mini-uv": ("mini-uv", "10K crates · PubGrub"),
    "jq": ("jq", "11 scored cases ≥ 5 ms"),
    "http": ("http", "6 epoll HTTP/1.1 routes"),
    "btree": ("btree", "10M keys · u64 & key16"),
}

# Ordered from C++-favored -> parity -> challenger-favored for immediate visual clarity
SPEED_ORDER = [
    "mini-wasm", "raster2d", "mini-sql", "cdcl-sat",
    "zlib", "bfs", "mini-uv", "jq",
]

# Representative (heaviest/primary) case per workload for the memory overview
PRIMARY_CASE = {
    "btree": "btree/ycsb10m-key16",
    "bfs": "bfs/rmat20-1t",
    "zlib": "zlib/silesia",
    "mini-sql": "mini-sql/tpch",
    "jq": "jq/access/compact/4t",
    "mini-uv": "mini-uv/crates-10k",
    "http": "http/plaintext/4w",
    "raster2d": "raster2d/tiger",
    "mini-wasm": "mini-wasm/coremark",
    "cdcl-sat": "cdcl-sat/3col120_5_2",
}


def el(parent, tag, text=None, **attrs):
    node = et.SubElement(parent, tag, {k.replace("_", "-"): str(v) for k, v in attrs.items()})
    if text is not None:
        node.text = str(text)
    return node


def txt(parent, x, y, value, size=13, color=INK, anchor="start", weight=400, family=FONT, style=None):
    attrs = dict(x=f"{x:.1f}", y=f"{y:.1f}", fill=color, font_size=str(size),
                 font_weight=str(weight), text_anchor=anchor, font_family=family)
    if style:
        attrs["font_style"] = style
    return el(parent, "text", value, **attrs)


def rect(parent, x, y, w, h, fill, rx=0, stroke=None, stroke_width=1, dash=None, opacity=None):
    attrs = dict(x=f"{x:.1f}", y=f"{y:.1f}", width=f"{max(0.0, w):.1f}", height=f"{max(0.0, h):.1f}",
                 fill=fill)
    if rx:
        attrs["rx"] = str(rx)
    if stroke:
        attrs["stroke"] = stroke
        attrs["stroke_width"] = str(stroke_width)
    if dash:
        attrs["stroke_dasharray"] = dash
    if opacity is not None:
        attrs["opacity"] = str(opacity)
    return el(parent, "rect", **attrs)


def line(parent, x1, y1, x2, y2, stroke=GRID, width=1, dash=None):
    attrs = dict(x1=f"{x1:.1f}", y1=f"{y1:.1f}", x2=f"{x2:.1f}", y2=f"{y2:.1f}",
                 stroke=stroke, stroke_width=str(width))
    if dash:
        attrs["stroke_dasharray"] = dash
    return el(parent, "line", **attrs)


def make_svg(width, height, title, desc):
    svg = et.Element("svg", xmlns="http://www.w3.org/2000/svg",
                     viewBox=f"0 0 {width} {height}", width=str(width), height=str(height),
                     role="img")
    el(svg, "title", title)
    el(svg, "desc", desc)
    # Crisp white card with subtle rounded border so it works on GitHub light & dark modes
    rect(svg, 0.5, 0.5, width - 1, height - 1, BG, rx=12, stroke=BORDER, stroke_width=1)
    return svg


def draw_header(svg, width, title, subtitle, badge):
    rect(svg, 28, 26, 5, 34, ACCENT, rx=2.5)
    txt(svg, 44, 46, title, size=22, weight=700, color=INK)
    txt(svg, 44, 68, subtitle, size=13, color=SUB)
    # Top-right metadata pill
    bw = len(badge) * 7.2 + 24
    bx = width - 28 - bw
    rect(svg, bx, 26, bw, 28, "#F1F5F9", rx=14, stroke="#E2E8F0", stroke_width=1)
    txt(svg, bx + bw / 2, 44, badge, size=12, weight=600, color=SUB, anchor="middle", family=MONO)


def draw_legend(svg, env, names, y, x_start=44):
    x = x_start
    for name in names:
        safety = env["builds"][name]["safety"]
        label = f"{LABELS.get(name, name)} [{safety}]"
        w = len(label) * 7.4 + 34
        rect(svg, x, y - 13, w, 24, "#F8FAFC", rx=12, stroke="#E2E8F0", stroke_width=1)
        rect(svg, x + 9, y - 6, 10, 10, PALETTE.get(name, MUTED), rx=2.5)
        txt(svg, x + 25, y + 3, label, size=12, weight=600, color=INK)
        x += w + 10


def speed_chart(env, summary, names):
    width = 1120
    rows_by_wl = {r["workload"]: r for r in report.workload_summary(summary, names)}
    scored_wls = [w for w in SPEED_ORDER if w in rows_by_wl and any(
        rows_by_wl[w]["variants"][n]["geomean"] is not None for n in names)]
    withheld_wls = [w for w in ("http", "btree") if w in rows_by_wl and all(
        rows_by_wl[w]["variants"][n]["geomean"] is None for n in names)]

    bar_h = 15
    bar_gap = 4
    group_h = len(names) * bar_h + (len(names) - 1) * bar_gap  # 91 px
    row_step = group_h + 24  # 115 px per workload

    x_left = 236
    x_right = 980
    plot_w = x_right - x_left
    max_val = 1.30

    def sx(val):
        return x_left + (val / max_val) * plot_w

    y_header_end = 130
    y_axis = y_header_end + 16
    y_plot_top = y_axis + 12
    y_plot_bottom = y_plot_top + len(scored_wls) * row_step - 10
    withheld_h = 104 if withheld_wls else 0
    height = int(y_plot_bottom + withheld_h + 36)

    title = "Speed Relative to C++ — Aligned Native (paired-v2)"
    subtitle = (f"Higher is faster · C++ = 1.00× dashed baseline · {summary['rounds']} Williams-balanced rounds · "
                f"{len(env['checks'])} independent oracles · zero outliers dropped")
    badge = f"{env['revision'][:7]} · x86-64-v3 · {summary['count']:,} samples"
    svg = make_svg(width, height, title, subtitle)
    draw_header(svg, width, title, subtitle, badge)
    draw_legend(svg, env, names, y=104)

    # Subtle green highlight for > 1.00x ("faster than C++")
    rect(svg, sx(1.0), y_plot_top - 4, sx(max_val) - sx(1.0), y_plot_bottom - y_plot_top + 4,
         FASTER_BG, rx=0)

    # Direction cue above axis
    txt(svg, sx(0.50), y_axis - 4, "← Slower than C++", size=11, weight=600, color=MUTED, anchor="middle")
    txt(svg, sx(1.15), y_axis - 4, "Faster than C++ →", size=11, weight=600, color=ACCENT, anchor="middle")

    # Vertical gridlines
    ticks = [0.0, 0.25, 0.50, 0.75, 1.00, 1.25]
    for t in ticks:
        tx = sx(t)
        is_ref = math.isclose(t, 1.0)
        line(svg, tx, y_plot_top - 4, tx, y_plot_bottom,
             stroke="#0F172A" if is_ref else GRID,
             width=1.6 if is_ref else 1,
             dash="5,4" if is_ref else None)
        txt(svg, tx, y_plot_bottom + 18, f"{t:.2f}×", size=11,
            weight=700 if is_ref else 500, color=INK if is_ref else MUTED,
            anchor="middle", family=MONO)

    # Draw each workload group
    for idx, wl in enumerate(scored_wls):
        gy = y_plot_top + idx * row_step
        if idx > 0:
            line(svg, 28, gy - 12, width - 28, gy - 12, stroke="#F1F5F9", width=1)
        label, desc = WORKLOAD_META.get(wl, (wl, ""))
        row = rows_by_wl[wl]
        # Left workload title & subtitle vertically centered in group
        cy = gy + group_h / 2
        txt(svg, 218, cy - 3, label, size=15, weight=700, color=INK, anchor="end")
        txt(svg, 218, cy + 15, desc, size=11, color=MUTED, anchor="end")

        for j, name in enumerate(names):
            by = gy + j * (bar_h + bar_gap)
            v = row["variants"][name]
            gm = v["geomean"]
            # Faint background track
            rect(svg, x_left, by, plot_w, bar_h, TRACK, rx=3, opacity=0.55)
            if gm is None:
                # Withheld single variant (e.g. rust on bfs)
                rect(svg, x_left + 1, by + 1, 140, bar_h - 2, "#FFFFFF", rx=2.5,
                     stroke="#CBD5E1", stroke_width=1, dash="3,3")
                txt(svg, x_left + 10, by + 11.5, "withheld (spread)", size=10.5,
                    color=MUTED, style="italic")
            else:
                bw = sx(min(gm, max_val)) - x_left
                color = PALETTE.get(name, MUTED)
                rect(svg, x_left, by, bw, bar_h, color, rx=3)
                # Direct numeric label + % delta right outside the bar, with subtle halo
                # so the 1.00x dashed baseline never strikes through digits.
                lx = x_left + bw + 8
                val_str = f"{gm:.2f}×"
                if name == "cpp":
                    delta_str = "ref"
                    delta_col = MUTED
                else:
                    pct = round((gm - 1.0) * 100)
                    delta_str = f"{pct:+d}%" if pct != 0 else "0%"
                    delta_col = ACCENT if pct > 0 else ("#B91C1C" if pct <= -15 else MUTED)
                halo_w = 48 + len(delta_str) * 7.0 + 6
                halo_bg = FASTER_BG if lx >= sx(1.0) - 2 else BG
                rect(svg, lx - 4, by + 0.5, halo_w, bar_h - 1, halo_bg, rx=3, opacity=0.92)
                txt(svg, lx, by + 11.5, val_str, size=12, weight=700, color=INK, family=MONO)
                txt(svg, lx + 48, by + 11.5, delta_str, size=11, weight=600, color=delta_col, family=MONO)

    # Withheld workloads footer box (scientific honesty without cluttering ratios)
    if withheld_wls:
        fy = y_plot_bottom + 32
        rect(svg, 28, fy, width - 56, 68, "#F8FAFC", rx=8, stroke="#E2E8F0", stroke_width=1)
        txt(svg, 44, fy + 22, "Withheld by paired-v2 stability gates (raw measurements retained in report.md):",
            size=12, weight=700, color=INK)
        notes = []
        if "http" in withheld_wls:
            res = summary["results"].get("http/plaintext/4w", {}).get("variants", {})
            vals = [res[n]["rps"]["median"] / 1e6 for n in names if n in res]
            span = f"{min(vals):.2f}–{max(vals):.2f}M req/s" if vals else ""
            notes.append(f"• http (6 routes): withheld (tail p99 jitter) — 4-worker plaintext reached {span} at 3.95–3.96 server cores")
        if "btree" in withheld_wls:
            u64 = summary["results"].get("btree/ycsb10m-u64", {}).get("variants", {})
            k16 = summary["results"].get("btree/ycsb10m-key16", {}).get("variants", {})
            u64_v = [u64[n]["wall_s"]["median"] for n in names if n in u64]
            k16_v = [k16[n]["wall_s"]["median"] for n in names if n in k16]
            span = f"u64 {min(u64_v):.2f}–{max(u64_v):.2f} s, key16 {min(k16_v):.2f}–{max(k16_v):.2f} s"
            notes.append(f"• btree (2 traces, 10M keys): withheld (split, probe VM core drift) — {span}")
        for k, note in enumerate(notes):
            txt(svg, 44, fy + 41 + k * 17, note, size=11.5, color=SUB)

    return svg


def builds_chart(env, summary, names):
    width = 1120
    height = 468
    title = "Build Speed & Binary Size — Combined 10-Workload Executable"
    subtitle = "Shorter / smaller is better · 8-CPU build budget (up to 8 parallel C++ compiles) · zero DWARF debug sections"
    badge = f"{env['revision'][:7]} · 1 binary / config"
    svg = make_svg(width, height, title, subtitle)
    draw_header(svg, width, title, subtitle, badge)
    draw_legend(svg, env, names, y=104)

    panels = [
        ("clean_s", "Clean Release Build (seconds)", lambda v: f"{v:.2f} s", 28, 134),
        ("incremental_s", "1-File Incremental Rebuild (seconds)", lambda v: f"{v:.2f} s", 574, 134),
        ("stripped_bytes", "Stripped Binary Size (KiB)", lambda v: f"{v / 1024:.0f} KiB", 28, 300),
        ("text_bytes", ".text Code Section (KiB)", lambda v: f"{v / 1024:.0f} KiB", 574, 300),
    ]
    pw, ph = 518, 148
    for key, ptitle, fmt, px, py in panels:
        rect(svg, px, py, pw, ph, "#F8FAFC", rx=10, stroke="#E2E8F0", stroke_width=1)
        txt(svg, px + 16, py + 24, ptitle, size=13.5, weight=700, color=INK)
        vals = {n: env["builds"][n][key] for n in names}
        ceil_v = max(vals.values()) or 1
        bx = px + 92
        bw_max = pw - 182
        for i, name in enumerate(names):
            ry = py + 38 + i * 21
            v = vals[name]
            txt(svg, px + 82, ry + 11.5, LABELS.get(name, name), size=12, weight=600,
                color=INK, anchor="end")
            rect(svg, bx, ry, bw_max, 14, "#E2E8F0", rx=3, opacity=0.55)
            w = max(4.0, (v / ceil_v) * bw_max)
            rect(svg, bx, ry, w, 14, PALETTE.get(name, MUTED), rx=3)
            txt(svg, bx + w + 8, ry + 11.5, fmt(v), size=11.5, weight=700, color=INK, family=MONO)
    return svg


def memory_chart(env, summary, names):
    width = 1120
    cases = summary["results"]
    rows = [(wl, PRIMARY_CASE[wl]) for wl in PRIMARY_CASE if PRIMARY_CASE[wl] in cases]

    row_h = 36
    y_top = 148
    height = y_top + len(rows) * row_h + 36
    title = "Median Peak Memory (RSS, MiB) — Primary Case per Workload"
    subtitle = "Each row is scaled to its own row maximum · worker peaks summed per sample before taking the median"
    badge = f"{env['revision'][:7]} · 10 workloads"
    svg = make_svg(width, height, title, subtitle)
    draw_header(svg, width, title, subtitle, badge)

    x_case = 28
    x_cols = 278
    col_w = (width - 28 - x_cols) / len(names)

    txt(svg, x_case, y_top - 14, "WORKLOAD / CASE", size=11.5, weight=700, color=MUTED)
    for i, name in enumerate(names):
        label = LABELS.get(name, name)
        cx = x_cols + (i + 0.5) * col_w
        lw = len(label) * 7.8
        sx_box = cx - (lw + 16) / 2
        rect(svg, sx_box, y_top - 25, 10, 10, PALETTE.get(name, MUTED), rx=2.5)
        txt(svg, sx_box + 16, y_top - 15, label, size=13, weight=700, color=INK, anchor="start")
    line(svg, 28, y_top - 4, width - 28, y_top - 4, stroke=GRID, width=1.2)

    for idx, (wl, case) in enumerate(rows):
        ry = y_top + idx * row_h + 4
        if idx > 0:
            line(svg, 28, ry - 4, width - 28, ry - 4, stroke="#F1F5F9", width=1)
        txt(svg, x_case, ry + 19, case, size=13, weight=600, color=INK, family=MONO)
        peaks = {n: cases[case]["variants"][n]["peak_rss_kib"]["median"] / 1024 for n in names}
        hi = max(peaks.values()) or 1
        lo = min(peaks.values())
        for i, name in enumerate(names):
            cx = x_cols + i * col_w + 6
            cw = col_w - 12
            val = peaks[name]
            rect(svg, cx, ry + 2, cw, 26, "#F1F5F9", rx=5)
            rect(svg, cx, ry + 2, cw * (val / hi), 26, PALETTE.get(name, MUTED), rx=5, opacity=0.22)
            # Crisp colored bottom accent bar
            rect(svg, cx, ry + 24, cw * (val / hi), 4, PALETTE.get(name, MUTED), rx=2)
            is_best = math.isclose(val, lo, rel_tol=0.01)
            txt(svg, cx + cw / 2, ry + 19, f"{val:,.1f} MiB", size=12,
                weight=700 if is_best else 500, color=INK, anchor="middle", family=MONO)
    return svg


def render_all(run_dir, out_dir, *, git=False, check=False):
    env, summary, samples = verify(run_dir, git=git, include_samples=True)
    if not all("peak_rss_kib" in row for row in samples):
        raise ValueError("choose a run with native peak memory accounting")
    available = set(env["builds"])
    names = [n for n in ORDER if n in available] + [n for n in sorted(available) if n not in ORDER]
    figures = {
        "speed": speed_chart(env, summary, names),
        "builds": builds_chart(env, summary, names),
        "memory": memory_chart(env, summary, names),
    }
    if not check:
        out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for key, svg in figures.items():
        path = out_dir / f"{key}.svg"
        et.indent(svg)
        data = et.tostring(svg, encoding="utf-8") + b"\n"
        if check:
            if not path.is_file() or path.read_bytes() != data:
                raise SystemExit(f"missing or stale chart: {path} (run './bench charts' to regenerate)")
        else:
            path.write_bytes(data)
        written.append(path)
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", nargs="?", type=Path, default=DEFAULT_RUN)
    parser.add_argument("output", nargs="?", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--git", action="store_true", help="also verify historical Git sources")
    parser.add_argument("--check", action="store_true", help="fail if SVG files are missing or stale")
    args = parser.parse_args(argv)
    for path in render_all(args.run, args.output, git=args.git, check=args.check):
        print(path)


if __name__ == "__main__":
    main()
