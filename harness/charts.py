#!/usr/bin/env python3
"""Generate clean, high-contrast SVG bar charts from verified receipts."""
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

# Authentic language brand colors
PALETTE = {
    "cpp": "#00599C",       # ISO C++ Blue
    "zig-fast": "#F7A41D",  # Zig Gold/Amber
    "rust": "#DE5B2B",      # Rust Terracotta Orange
    "blood": "#991B1B",     # Deep Blood Crimson
    "zig-safe": "#92400E",  # Deep Zig Amber-Bronze
    "go": "#087F99",
    "java": "#7C3AED",
    "js": "#237643",
    "js-bun": "#B34673",
    "js-bun-aot": "#783B62",
}
BAR_TEXT = {
    "cpp": "#FFFFFF",
    "zig-fast": "#0F172A",
    "rust": "#FFFFFF",
    "blood": "#FFFFFF",
    "zig-safe": "#FFFFFF",
}
LABELS = {
    "cpp": "C++",
    "zig-fast": "Zig Fast",
    "rust": "Rust",
    "blood": "Blood",
    "zig-safe": "Zig Safe",
    "go": "Go",
    "java": "Java",
    "js": "Node.js",
    "js-bun": "Bun",
    "js-bun-aot": "Bun pkg",
}
ORDER = ["cpp", "zig-fast", "rust", "blood", "zig-safe", "go", "java", "js", "js-bun", "js-bun-aot"]

INK = "#0F172A"
SUB = "#475569"
MUTED = "#64748B"
GRID = "#E2E8F0"
TRACK = "#F1F5F9"
BG = "#FFFFFF"
BORDER = "#CBD5E1"
POS_GREEN = "#047857"

WORKLOAD_META = {
    "mini-wasm": ("mini-wasm", "Bytecode VM · CoreMark"),
    "raster2d": ("raster2d", "Numeric loops · Tiger"),
    "mini-sql": ("mini-sql", "Query engine · TPC-H"),
    "cdcl-sat": ("cdcl-sat", "Branch-heavy · SAT"),
    "zlib": ("zlib", "Bit-level decode · 2 cases"),
    "bfs": ("bfs", "Graph traversal · RMAT-20"),
    "mini-uv": ("mini-uv", "Pkg resolver · 10K crates"),
    "jq": ("jq", "Streaming JSON · 11 cases"),
    "http": ("http", "6 epoll HTTP/1.1 routes"),
    "btree": ("btree", "10M keys · u64 & key16"),
}

SPEED_ORDER = [
    "mini-wasm", "raster2d", "mini-sql", "cdcl-sat",
    "zlib", "bfs", "mini-uv", "jq",
]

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


def draw_lang_icon(parent, name, x, y, size=16):
    """Draw a recognizable vector emblem for each language at (x, y)."""
    c = PALETTE.get(name, MUTED)
    scale = size / 20.0
    g = el(parent, "g", transform=f"translate({x:.1f},{y:.1f}) scale({scale:.3f})")
    if name == "cpp":
        el(g, "polygon", points="10,1 18,5.5 18,14.5 10,19 2,14.5 2,5.5", fill=c)
        el(g, "path", d="M11.3 12.2A3.2 3.2 0 1 1 11.3 7.8", fill="none",
           stroke="#FFFFFF", stroke_width="2", stroke_linecap="round")
        el(g, "path", d="M12.7 10h2.6M14 8.7v2.6", stroke="#FFFFFF",
           stroke_width="1.4", stroke_linecap="round")
    elif name == "rust":
        el(g, "circle", cx="10", cy="10", r="6.2", fill="none", stroke=c, stroke_width="2.6")
        for x1, y1, x2, y2 in [(10, 1.3, 10, 3.5), (10, 16.5, 10, 18.7),
                               (1.3, 10, 3.5, 10), (16.5, 10, 18.7, 10),
                               (3.8, 3.8, 5.4, 5.4), (14.6, 14.6, 16.2, 16.2),
                               (16.2, 3.8, 14.6, 5.4), (5.4, 14.6, 3.8, 16.2)]:
            el(g, "line", x1=str(x1), y1=str(y1), x2=str(x2), y2=str(y2),
               stroke=c, stroke_width="2.2", stroke_linecap="round")
        txt(g, 10, 13, "R", size=8.5, color=c, anchor="middle", weight=800)
    elif name == "blood":
        el(g, "path", d="M10 1.8 C10 1.8 4 8.8 4 12.8 A6 6 0 0 0 16 12.8 C16 8.8 10 1.8 10 1.8 Z", fill=c)
        el(g, "path", d="M7.5 12.5 A2.6 2.6 0 0 0 9.6 15", fill="none",
           stroke="#FCA5A5", stroke_width="1.3", stroke_linecap="round")
    elif name == "zig-fast":
        el(g, "rect", x="1", y="1", width="18", height="18", rx="4", fill=c)
        el(g, "path", d="M5.2 6.2 H14.8 L7.4 13.8 H14.8", fill="none",
           stroke="#0F172A", stroke_width="2.4", stroke_linecap="round", stroke_linejoin="round")
    elif name == "zig-safe":
        el(g, "path", d="M10 1.5 L17.5 4.2 V10.2 C17.5 14.5 14.2 17.6 10 19 C5.8 17.6 2.5 14.5 2.5 10.2 V4.2 Z", fill=c)
        el(g, "path", d="M6.4 7.2 H13.6 L7.8 13.0 H13.6", fill="none",
           stroke="#FFFFFF", stroke_width="2", stroke_linecap="round", stroke_linejoin="round")
    else:
        rect(g, 1, 1, 18, 18, c, rx=4)
        txt(g, 10, 13.5, LABELS[name][0], size=11, color=BG, anchor="middle", weight=800)


def make_svg(width, height, title, desc):
    svg = et.Element("svg", xmlns="http://www.w3.org/2000/svg",
                     viewBox=f"0 0 {width} {height}", width=str(width), height=str(height),
                     role="img")
    el(svg, "title", title)
    el(svg, "desc", desc)
    rect(svg, 0.5, 0.5, width - 1, height - 1, BG, rx=12, stroke=BORDER, stroke_width=1)
    return svg


def draw_header(svg, width, title, subtitle, badge):
    txt(svg, 32, 46, title, size=22, weight=800, color=INK)
    txt(svg, 32, 68, subtitle, size=13, color=SUB)
    bw = len(badge) * 7.2 + 24
    bx = width - 28 - bw
    rect(svg, bx, 26, bw, 28, "#F1F5F9", rx=14, stroke="#E2E8F0", stroke_width=1)
    txt(svg, bx + bw / 2, 44, badge, size=12, weight=600, color=SUB, anchor="middle", family=MONO)


def draw_legend(svg, env, names, y, x_start=32):
    x = x_start
    for name in names:
        safety = env["builds"][name]["safety"]
        label = f"{LABELS.get(name, name)} [{safety}]"
        w = len(label) * 7.4 + 40
        rect(svg, x, y - 14, w, 26, "#F8FAFC", rx=13, stroke="#E2E8F0", stroke_width=1)
        draw_lang_icon(svg, name, x + 7, y - 9, size=16)
        txt(svg, x + 29, y + 3, label, size=12, weight=700, color=INK)
        x += w + 10


def speed_chart(env, summary, names):
    width = 1120
    rows_by_wl = {r["workload"]: r for r in report.workload_summary(summary, names)}
    scored_wls = [w for w in SPEED_ORDER if w in rows_by_wl and any(
        rows_by_wl[w]["variants"][n]["geomean"] is not None for n in names)]
    withheld_wls = [w for w in ("http", "btree") if w in rows_by_wl and all(
        rows_by_wl[w]["variants"][n]["geomean"] is None for n in names)]

    bar_h = 17
    bar_gap = 3
    group_h = len(names) * bar_h + (len(names) - 1) * bar_gap  # 97 px
    group_gap = 32  # generous gap so workloads never stick together
    row_step = group_h + group_gap

    x_left = 236
    x_right = 980
    plot_w = x_right - x_left
    max_val = 1.30

    def sx(val):
        return x_left + (val / max_val) * plot_w

    y_header_end = 128
    y_axis = y_header_end + 16
    y_plot_top = y_axis + 14
    y_plot_bottom = y_plot_top + len(scored_wls) * row_step - group_gap + 10
    withheld_h = 104 if withheld_wls else 0
    height = int(y_plot_bottom + withheld_h + 36)

    title = "Speed Relative to C++ — 10 Real-World Workloads"
    subtitle = (f"Higher is faster · C++ = 1.00× dashed baseline · {summary['rounds']} rounds · "
                f"{len(env['checks'])} independent oracles · zero outliers dropped")
    badge = f"{env['revision'][:7]} · x86-64-v3 · {summary['count']:,} samples"
    svg = make_svg(width, height, title, subtitle)
    draw_header(svg, width, title, subtitle, badge)
    draw_legend(svg, env, names, y=102)

    txt(svg, sx(0.50), y_axis - 4, "← Slower than C++", size=11, weight=600, color=MUTED, anchor="middle")
    txt(svg, sx(1.15), y_axis - 4, "Faster than C++ →", size=11, weight=700, color=INK, anchor="middle")

    for t in (0.0, 0.25, 0.50, 0.75, 1.00, 1.25):
        tx = sx(t)
        is_ref = math.isclose(t, 1.0)
        line(svg, tx, y_plot_top - 4, tx, y_plot_bottom,
             stroke=INK if is_ref else GRID,
             width=1.6 if is_ref else 1,
             dash="5,4" if is_ref else None)
        txt(svg, tx, y_plot_bottom + 18, f"{t:.2f}×", size=11,
            weight=700 if is_ref else 500, color=INK if is_ref else MUTED,
            anchor="middle", family=MONO)

    for idx, wl in enumerate(scored_wls):
        gy = y_plot_top + idx * row_step
        if idx > 0:
            line(svg, 28, gy - group_gap / 2, width - 28, gy - group_gap / 2, stroke=GRID, width=1)
        label, desc = WORKLOAD_META.get(wl, (wl, ""))
        row = rows_by_wl[wl]
        cy = gy + group_h / 2
        txt(svg, 218, cy - 3, label, size=15, weight=800, color=INK, anchor="end")
        txt(svg, 218, cy + 15, desc, size=11, color=MUTED, anchor="end")

        for j, name in enumerate(names):
            by = gy + j * (bar_h + bar_gap)
            v = row["variants"][name]
            gm = v["geomean"]
            rect(svg, x_left, by, plot_w, bar_h, TRACK, rx=3.5, opacity=0.6)
            if gm is None:
                rect(svg, x_left + 1, by + 1, 185, bar_h - 2, "#FFFFFF", rx=3,
                     stroke="#CBD5E1", stroke_width=1, dash="3,3")
                txt(svg, x_left + 10, by + 12.5, f"{LABELS.get(name, name)} · withheld (spread)",
                    size=10.5, weight=600, color=MUTED)
            else:
                bw = sx(min(gm, max_val)) - x_left
                color = PALETTE.get(name, MUTED)
                rect(svg, x_left, by, bw, bar_h, color, rx=3.5)
                # Language name rendered directly inside the bar
                txt(svg, x_left + 9, by + 12.5, LABELS.get(name, name),
                    size=11, weight=700, color=BAR_TEXT.get(name, "#FFFFFF"))
                lx = x_left + bw + 8
                val_str = f"{gm:.2f}×"
                if name == "cpp":
                    delta_str, delta_col = "ref", MUTED
                else:
                    pct = round((gm - 1.0) * 100)
                    delta_str = f"{pct:+d}%" if pct != 0 else "0%"
                    delta_col = POS_GREEN if pct > 0 else ("#B91C1C" if pct <= -15 else MUTED)
                halo_w = 48 + len(delta_str) * 7.0 + 6
                rect(svg, lx - 4, by + 0.5, halo_w, bar_h - 1, BG, rx=3, opacity=0.96)
                txt(svg, lx, by + 12.5, val_str, size=12, weight=700, color=INK, family=MONO)
                txt(svg, lx + 48, by + 12.5, delta_str, size=11, weight=600, color=delta_col, family=MONO)

    if withheld_wls:
        fy = y_plot_bottom + 32
        rect(svg, 28, fy, width - 56, 68, "#F8FAFC", rx=8, stroke="#E2E8F0", stroke_width=1)
        txt(svg, 44, fy + 22, "Withheld by stability gates (raw measurements retained in report.md):",
            size=12, weight=700, color=INK)
        notes = []
        if "http" in withheld_wls:
            res = summary["results"].get("http/plaintext/4w", {}).get("variants", {})
            vals = [res[n]["rps"]["median"] / 1e6 for n in names if n in res]
            span = f"{min(vals):.2f}–{max(vals):.2f}M req/s" if vals else ""
            notes.append(f"• http (6 routes): withheld (tail p99 jitter) — 4-worker plaintext reached {span}")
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
    height = 486
    title = "Build Speed & Binary Size — Combined 10-Workload Executable"
    subtitle = "Shorter / smaller is better · 8-CPU build budget · zero DWARF debug sections"
    badge = f"{env['revision'][:7]} · 1 binary / config"
    svg = make_svg(width, height, title, subtitle)
    draw_header(svg, width, title, subtitle, badge)
    draw_legend(svg, env, names, y=102)

    panels = [
        ("clean_s", "Clean Release Build (seconds)", lambda v: f"{v + 1e-9:.2f} s", 28, 132),
        ("incremental_s", "1-File Incremental Rebuild (seconds)", lambda v: f"{v + 1e-9:.2f} s", 574, 132),
        ("stripped_bytes", "Stripped Binary Size (KiB)", lambda v: f"{v / 1024:.0f} KiB", 28, 308),
        ("text_bytes", ".text Code Section (KiB)", lambda v: f"{v / 1024:.0f} KiB", 574, 308),
    ]
    pw, ph = 518, 158
    for key, ptitle, fmt, px, py in panels:
        rect(svg, px, py, pw, ph, "#F8FAFC", rx=10, stroke="#E2E8F0", stroke_width=1)
        txt(svg, px + 16, py + 24, ptitle, size=13.5, weight=800, color=INK)
        vals = {n: env["builds"][n][key] for n in names}
        ceil_v = max(vals.values()) or 1
        bx = px + 16
        bw_max = pw - 108
        for i, name in enumerate(names):
            ry = py + 38 + i * 22
            v = vals[name]
            rect(svg, bx, ry, bw_max, 16, "#E2E8F0", rx=3.5, opacity=0.55)
            w = max(4.0, (v / ceil_v) * bw_max)
            rect(svg, bx, ry, w, 16, PALETTE.get(name, MUTED), rx=3.5)
            label = LABELS.get(name, name)
            if w >= len(label) * 7.5 + 14:
                txt(svg, bx + 8, ry + 12, label, size=10.5, weight=700, color=BAR_TEXT.get(name, "#FFFFFF"))
            else:
                txt(svg, bx + w + 7, ry + 12, label, size=10.5, weight=700, color=INK)
            txt(svg, px + pw - 16, ry + 12, fmt(v), size=11.5, weight=700, color=INK, anchor="end", family=MONO)
    return svg


def runtime_speed_chart(env, summary, names):
    rows = report.workload_summary(summary, names, common=True)
    width, top, step = 1360, 128, 52
    title = "Speed relative to C++ · runtime-v1"
    subtitle = ("Geometric mean over cases unflagged for every build · higher is faster · "
                "bars relative to the fastest build in each row")
    badge = f"{env['revision'][:7]} · {summary['rounds']} rounds · {summary['count']:,} samples"
    svg = make_svg(width, top + len(rows) * step + 52, title, subtitle)
    draw_header(svg, width, title, subtitle, badge)
    txt(svg, 32, top - 14, "Workload", weight=700)
    txt(svg, 208, top - 14, "Shared", anchor="end", weight=700)
    cell = (width - 32 - 224) / len(names)
    for i, name in enumerate(names):
        txt(svg, 224 + (i + .5) * cell, top - 14, LABELS[name], anchor="middle", weight=700)
    for idx, row in enumerate(rows):
        y = top + idx * step
        line(svg, 32, y, width - 32, y)
        txt(svg, 32, y + 30, row["workload"], weight=700, family=MONO)
        count = len(row["common_cases"])
        txt(svg, 208, y + 30, f"{count}/{row['total_cases']}", color=SUB, anchor="end", family=MONO)
        if not count:
            txt(svg, 236, y + 30, "Withheld · no case passed the stability checks for every build", color=SUB)
            continue
        ratios = [row["variants"][name]["geomean"] for name in names]
        peak = max(ratios)
        for i, (name, value) in enumerate(zip(names, ratios)):
            x = 224 + i * cell + 6
            rect(svg, x, y + 37, cell - 12, 4, GRID, rx=2)
            rect(svg, x, y + 37, (cell - 12) * value / peak, 4, PALETTE[name], rx=2)
            txt(svg, x + (cell - 12) / 2, y + 26, f"{value:.3g}×", family=MONO, anchor="middle",
                weight=700 if value == peak else 500)
    txt(svg, 32, top + len(rows) * step + 25,
        "Bun pkg includes precompiled bytecode and the engine. JIT remains enabled. See report.md for per-case measurements and flags.",
        size=12, color=SUB)
    return svg


def workload_badge(env):
    count = len(env["workloads"])
    return f"{env['revision'][:7]} · {count} workload{'s' if count != 1 else ''}"


def runtime_builds_chart(env, summary, names):
    width, top, step = 1160, 128, 42
    title = "Build time and artifact size · runtime-v1"
    subtitle = "One build and one rebuild per compiled artifact · same scale in seconds · a dash means no compilation step"
    svg = make_svg(width, top + step * len(names) + 54, title, subtitle)
    draw_header(svg, width, title, subtitle, workload_badge(env))
    builds = env["builds"]
    txt(svg, 32, top - 14, "Configuration", weight=700)
    txt(svg, 810, top - 14, "Format", weight=700)
    txt(svg, width - 32, top - 14, "Size (bytes)", weight=700, anchor="end")
    for idx, name in enumerate(names):
        y = top + idx * step
        line(svg, 32, y, width - 32, y)
        txt(svg, 32, y + 26, name, weight=700, family=MONO)
        txt(svg, 810, y + 26, report.ARTIFACT_FORMATS.get(name, "ELF"))
        txt(svg, width - 32, y + 26, f"{builds[name]['bytes']:,}", anchor="end", family=MONO)
    peak = max(max(row["clean_s"] or 0, row["incremental_s"] or 0) for row in builds.values())
    for key, label, x in [("clean_s", "Clean build", 180), ("incremental_s", "Driver rebuild", 490)]:
        txt(svg, x, top - 14, label, weight=700)
        for idx, name in enumerate(names):
            y = top + idx * step
            value = builds[name][key]
            if value is not None:
                rect(svg, x, y + 14, 200, 14, TRACK, rx=3)
                rect(svg, x, y + 14, 200 * value / peak, 14, PALETTE[name], rx=3)
            txt(svg, x + 280, y + 26, "—" if value is None else f"{value:.3f} s",
                anchor="end", family=MONO)
    txt(svg, 32, top + step * len(names) + 26,
        "Source and JAR sizes exclude the runtime. Bun standalone includes the engine. The formats have different contents.",
        size=12, color=SUB)
    return svg


def memory_chart(env, summary, names):
    width = 1460 if env.get("comparison") == report.RUNTIME else 1120
    cases = summary["results"]
    rows = [(wl, PRIMARY_CASE[wl]) for wl in PRIMARY_CASE if PRIMARY_CASE[wl] in cases]

    row_h = 38
    y_top = 148
    height = y_top + len(rows) * row_h + 36
    title = "Median Peak Memory (RSS, MiB) — Primary Case per Workload"
    subtitle = "Each row is scaled to its own row maximum · worker peaks summed per sample before taking the median"
    badge = workload_badge(env) if env.get("comparison") == report.RUNTIME else f"{env['revision'][:7]} · 10 workloads"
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
        sx_box = cx - (lw + 22) / 2
        draw_lang_icon(svg, name, sx_box, y_top - 28, size=16)
        txt(svg, sx_box + 22, y_top - 15, label, size=13, weight=700, color=INK, anchor="start")
    line(svg, 28, y_top - 4, width - 28, y_top - 4, stroke=GRID, width=1.2)

    for idx, (wl, case) in enumerate(rows):
        ry = y_top + idx * row_h + 5
        if idx > 0:
            line(svg, 28, ry - 5, width - 28, ry - 5, stroke="#F1F5F9", width=1)
        txt(svg, x_case, ry + 19, case, size=13, weight=600, color=INK, family=MONO)
        peaks = {n: cases[case]["variants"][n]["peak_rss_kib"]["median"] / 1024 for n in names}
        hi = max(peaks.values()) or 1
        lo = min(peaks.values())
        for i, name in enumerate(names):
            cx = x_cols + i * col_w + 6
            cw = col_w - 12
            val = peaks[name]
            rect(svg, cx, ry + 2, cw, 26, "#F1F5F9", rx=5)
            rect(svg, cx, ry + 2, cw * (val / hi), 26, PALETTE.get(name, MUTED), rx=5, opacity=0.18)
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
    runtime = env.get("comparison") == report.RUNTIME
    figures = {
        "speed": (runtime_speed_chart if runtime else speed_chart)(env, summary, names),
        "builds": (runtime_builds_chart if runtime else builds_chart)(env, summary, names),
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
