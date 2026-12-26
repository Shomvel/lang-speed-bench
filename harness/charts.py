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

DEFAULT_RUN = ROOT / "results" / "20261225-linux-x86_64-v3-paired-v4"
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
}
ORDER = ["cpp", "zig-fast", "rust", "blood", "zig-safe"]

INK = "#0F172A"
SUB = "#475569"
MUTED = "#64748B"
GRID = "#E2E8F0"
TRACK = "#F1F5F9"
BG = "#FFFFFF"
BORDER = "#CBD5E1"
POS_GREEN = "#047857"

WORKLOAD_META_V3 = {
    "mini-wasm": ("mini-wasm", "Bytecode VM · CoreMark"),
    "raster2d": ("raster2d", "Numeric loops · Tiger"),
    "mini-sql": ("mini-sql", "Query engine · TPC-H"),
    "cdcl-sat": ("cdcl-sat", "Branch-heavy · SAT"),
    "zlib": ("zlib", "Bit-level decode · 2 cases"),
    "bfs": ("bfs", "Graph traversal · RMAT-20"),
    "mini-uv": ("mini-uv", "Pkg resolver · 10K crates"),
    "jq": ("jq", "Streaming JSON · 17 cases"),
    "http": ("http", "Loopback HTTP/1.1 · 6 routes"),
    "btree": ("btree", "10M keys · u64 & key16"),
}

WORKLOAD_META_V4 = {
    "mini-wasm": ("mini-wasm", "Bytecode VM · 101 modules"),
    "raster2d": ("raster2d", "2D raster · 105 SVGs"),
    "mini-sql": ("mini-sql", "Query engine · TPC-H SF0.25"),
    "cdcl-sat": ("cdcl-sat", "CDCL SAT · 100 formulas"),
    "zlib": ("zlib", "Bit-level decode · 2 cases"),
    "bfs": ("bfs", "Graph BFS · RMAT + Road"),
    "mini-uv": ("mini-uv", "Pkg resolver · Crates + PyPI"),
    "jq": ("jq", "Streaming JSON · 5 cases"),
    "http": ("http", "Loopback HTTP/1.1 · 4 routes"),
    "btree": ("btree", "4M keys · u64 & key16"),
}

SPEED_ORDER = [
    "mini-wasm", "raster2d", "mini-sql", "cdcl-sat",
    "btree", "zlib", "bfs", "http", "mini-uv", "jq",
]

PRIMARY_CASE = {
    "btree": ("btree/ycsb4m-key16", "btree/ycsb10m-key16"),
    "bfs": ("bfs/rmat20-1t",),
    "zlib": ("zlib/silesia",),
    "mini-sql": ("mini-sql/hash-join", "mini-sql/tpch"),
    "jq": ("jq/access/compact/4t",),
    "mini-uv": ("mini-uv/pypi-backtrack", "mini-uv/crates-10k"),
    "http": ("http/plaintext/4w",),
    "raster2d": ("raster2d/vgcpu-dense", "raster2d/tiger"),
    "mini-wasm": ("mini-wasm/algorithms-45", "mini-wasm/coremark"),
    "cdcl-sat": ("cdcl-sat/industrial-40", "cdcl-sat/3col120_5_2"),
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
    else:
        el(g, "path", d="M10 1.5 L17.5 4.2 V10.2 C17.5 14.5 14.2 17.6 10 19 C5.8 17.6 2.5 14.5 2.5 10.2 V4.2 Z", fill=c)
        el(g, "path", d="M6.4 7.2 H13.6 L7.8 13.0 H13.6", fill="none",
           stroke="#FFFFFF", stroke_width="2", stroke_linecap="round", stroke_linejoin="round")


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
    width = 1160
    rows_by_wl = {r["workload"]: r for r in report.workload_summary(summary, names)}
    scored_wls = [w for w in SPEED_ORDER if w in rows_by_wl and any(
        rows_by_wl[w]["variants"][n]["geomean"] is not None for n in names)]
    withheld_wls = [w for w in ("http", "btree") if w in rows_by_wl and all(
        rows_by_wl[w]["variants"][n]["geomean"] is None for n in names)]

    contenders = [n for n in names if n != "cpp"]

    # Overall equal-weight geomean across scored workloads per build
    overall = {}
    for n in names:
        vals = [rows_by_wl[w]["variants"][n]["geomean"] for w in scored_wls
                if rows_by_wl[w]["variants"][n]["geomean"] is not None]
        overall[n] = math.exp(sum(math.log(x) for x in vals) / len(vals)) if vals else None

    # Tight diverging scale [-20%, +20%] so typical 2-16% differences fill the full width;
    # extreme outliers (< 0.80x, e.g. raster2d -38%/-35%) are cleanly compressed with a // break.
    all_gms = [rows_by_wl[w]["variants"][n]["geomean"] for w in scored_wls for n in contenders
               if rows_by_wl[w]["variants"][n]["geomean"] is not None]
    lo_lin = 0.80
    hi_lin = max(1.20, math.ceil((max(all_gms, default=1.15) + 0.04) * 20) / 20)
    has_break = any(g < lo_lin - 1e-6 for g in all_gms)
    lo_vis = lo_lin - (0.065 if has_break else 0.02)

    # 2-column layout: 5 workloads left, 5 workloads right (compact, zero dead space)
    mid = (len(scored_wls) + 1) // 2
    columns = [scored_wls[:mid], scored_wls[mid:]]

    bar_h = 16
    bar_gap = 4
    group_h = len(contenders) * bar_h + (len(contenders) - 1) * bar_gap  # 76 px
    wl_head_h = 24
    card_pad_y = 12
    card_h = wl_head_h + group_h + card_pad_y * 2  # 124 px
    row_gap = 12
    col_gap = 18

    y_hero = 126
    hero_h = 64
    y_grid_top = y_hero + hero_h + 28
    max_rows = max(len(c) for c in columns)
    y_grid_bottom = y_grid_top + max_rows * card_h + (max_rows - 1) * row_gap
    withheld_h = 98 if withheld_wls else 0
    foot_h = 34
    height = int(y_grid_bottom + withheld_h + foot_h + 14)

    title = "Speed vs C++ Baseline (1.00×) — 10 Real-World Workloads"
    subtitle = (f"Diverging delta from C++ (0%) · right is faster, left is slower · "
                f"{summary['rounds']} rounds · {len(env['checks'])} oracles · zero outliers dropped")
    badge = f"{env['revision'][:7]} · x86-64-v3 · {summary['count']:,} samples"
    svg = make_svg(width, height, title, subtitle)
    draw_header(svg, width, title, subtitle, badge)
    draw_legend(svg, env, names, y=100)

    # Overall 10-workload geomean summary card
    rect(svg, 28, y_hero, width - 56, hero_h, "#F8FAFC", rx=10, stroke="#CBD5E1", stroke_width=1)
    txt(svg, 44, y_hero + 26, "OVERALL GEOMEAN", size=11, weight=800, color=SUB)
    txt(svg, 44, y_hero + 44, f"{len(scored_wls)} equal-weight workloads", size=11, color=MUTED)
    card_x0 = 224
    card_gap = 10
    card_w = (width - 42 - card_x0 - card_gap * (len(names) - 1)) / len(names)
    for i, name in enumerate(names):
        cx = card_x0 + i * (card_w + card_gap)
        cy = y_hero + 9
        gm = overall[name]
        is_ref = (name == "cpp")
        rect(svg, cx, cy, card_w, hero_h - 18, BG, rx=8,
             stroke=PALETTE.get(name, BORDER) if not is_ref else INK,
             stroke_width=1.6 if is_ref else 1.2)
        draw_lang_icon(svg, name, cx + 10, cy + 15, size=16)
        txt(svg, cx + 32, cy + 19, LABELS.get(name, name), size=11.5, weight=700, color=INK)
        if gm is None:
            txt(svg, cx + 32, cy + 36, "n/a", size=12, weight=600, color=MUTED, family=MONO)
        else:
            if is_ref:
                delta_str, delta_col = "ref", SUB
            else:
                pct = round((gm - 1.0) * 100)
                delta_str = f"{pct:+d}%" if pct != 0 else "0%"
                delta_col = POS_GREEN if pct > 0 else ("#B91C1C" if pct <= -5 else SUB)
            txt(svg, cx + 32, cy + 37, f"{gm:.2f}×", size=13.5, weight=800, color=INK, family=MONO)
            txt(svg, cx + card_w - 10, cy + 37, delta_str, size=12, weight=700,
                color=delta_col, anchor="end", family=MONO)

    col_w = (width - 56 - col_gap) / 2  # 543 px per column
    meta = WORKLOAD_META_V4 if env.get("comparison") in report.TAIL_DECOUPLED else WORKLOAD_META_V3

    for ci, col_wls in enumerate(columns):
        cx0 = 28 + ci * (col_w + col_gap)
        x_lang_end = cx0 + 76
        x_left = cx0 + 86
        x_right = cx0 + col_w - 14
        plot_w = x_right - x_left

        def sx(val):
            if val < lo_lin:
                # Compress extreme negative outliers smoothly into [lo_vis, lo_lin - 0.015]
                extra = min(1.0, (lo_lin - val) / 0.25)
                mapped = lo_lin - 0.020 - extra * (lo_lin - 0.020 - lo_vis)
            else:
                mapped = min(hi_lin, val)
            return x_left + ((mapped - lo_vis) / (hi_lin - lo_vis)) * plot_w

        x_zero = sx(1.0)
        # Column direction header
        txt(svg, (x_left + x_zero) / 2, y_grid_top - 8, "← Slower than C++",
            size=10.5, weight=700, color="#991B1B", anchor="middle")
        txt(svg, (x_zero + x_right) / 2, y_grid_top - 8, "Faster than C++ →",
            size=10.5, weight=700, color=POS_GREEN, anchor="middle")

        ticks = [0.80, 0.90, 1.00, 1.10, 1.20]
        if hi_lin > 1.21:
            ticks.append(round(hi_lin, 2))

        for ri, wl in enumerate(col_wls):
            cy0 = y_grid_top + ri * (card_h + row_gap)
            rect(svg, cx0, cy0, col_w, card_h, "#FFFFFF", rx=10, stroke="#E2E8F0", stroke_width=1)
            label, desc = meta.get(wl, (wl, ""))
            txt(svg, cx0 + 14, cy0 + 22, label, size=14.5, weight=800, color=INK)
            txt(svg, cx0 + col_w - 14, cy0 + 21, desc, size=11, color=MUTED, anchor="end")

            by_top = cy0 + wl_head_h + card_pad_y
            by_bot = by_top + group_h

            # Subtle left/right tint inside each card's plot area
            rect(svg, x_left, by_top - 2, x_zero - x_left, group_h + 4, "#FEF2F2", opacity=0.42)
            rect(svg, x_zero, by_top - 2, x_right - x_zero, group_h + 4, "#ECFDF5", opacity=0.45)

            # Vertical gridlines inside card
            for tk in ticks:
                tx = sx(tk)
                is_ref = math.isclose(tk, 1.0, abs_tol=1e-6)
                if not is_ref:
                    line(svg, tx, by_top - 2, tx, by_bot + 2, stroke=GRID, width=1, dash="2,3")

            row = rows_by_wl[wl]
            tie_markers = []
            for j, name in enumerate(contenders):
                by = by_top + j * (bar_h + bar_gap)
                v = row["variants"][name]
                gm = v["geomean"]
                color = PALETTE.get(name, MUTED)

                rect(svg, cx0 + 12, by + 3, 7, 10, color, rx=2)
                txt(svg, x_lang_end, by + 12, LABELS.get(name, name),
                    size=10.5, weight=700, color=SUB, anchor="end")
                rect(svg, x_left, by + 1, plot_w, bar_h - 2, TRACK, rx=3, opacity=0.42)

                if gm is None:
                    rect(svg, x_zero - 50, by + 1, 100, bar_h - 2, BG, rx=3,
                         stroke="#CBD5E1", stroke_width=1, dash="3,3")
                    txt(svg, x_zero, by + 12, "withheld", size=10, weight=600,
                        color=MUTED, anchor="middle")
                    continue

                bx = sx(gm)
                pct = round((gm - 1.0) * 100)
                delta_str = f"{pct:+d}%" if pct != 0 else "0%"
                val_label = f"{gm:.2f}× ({delta_str})"
                delta_col = POS_GREEN if pct > 0 else ("#B91C1C" if pct <= -10 else INK)

                if abs(bx - x_zero) < 2.5:
                    tie_markers.append((x_zero, by + bar_h / 2, color))
                    txt(svg, x_zero + 10, by + 12, val_label, size=10.5, weight=700,
                        color=SUB, anchor="start", family=MONO)
                elif bx > x_zero:
                    bw = bx - x_zero
                    rect(svg, x_zero, by + 1, bw, bar_h - 2, color, rx=3)
                    if bx + 86 > x_right:
                        txt(svg, bx - 6, by + 12, val_label, size=10.5, weight=700,
                            color=BAR_TEXT.get(name, "#FFFFFF"), anchor="end", family=MONO)
                    else:
                        txt(svg, bx + 6, by + 12, val_label, size=10.5, weight=700,
                            color=delta_col, anchor="start", family=MONO)
                else:
                    bw = x_zero - bx
                    rect(svg, bx, by + 1, bw, bar_h - 2, color, rx=3)
                    if gm < lo_lin - 1e-6:
                        # Crisp diagonal axis-break "//" across the compressed outlier bar
                        brk_x = sx(lo_lin) - 3
                        el(svg, "polygon",
                           points=f"{brk_x-4:.1f},{by+bar_h:.1f} {brk_x+1:.1f},{by:.1f} {brk_x+6:.1f},{by:.1f} {brk_x+1:.1f},{by+bar_h:.1f}",
                           fill=BG)
                        line(svg, brk_x - 4, by + bar_h, brk_x + 1, by, stroke=color, width=1.4)
                        line(svg, brk_x + 1, by + bar_h, brk_x + 6, by, stroke=color, width=1.4)
                        # Place crisp white label inside the wide bar
                        txt(svg, x_zero - 8, by + 12, val_label, size=10.5, weight=700,
                            color=BAR_TEXT.get(name, "#FFFFFF"), anchor="end", family=MONO)
                    elif bx - 84 < x_left:
                        txt(svg, bx + 6, by + 12, val_label, size=10.5, weight=700,
                            color=BAR_TEXT.get(name, "#FFFFFF"), anchor="start", family=MONO)
                    else:
                        txt(svg, bx - 6, by + 12, val_label, size=10.5, weight=700,
                            color=delta_col, anchor="end", family=MONO)

            # Bold C++ 1.00x baseline spine on top of bars, tie markers on top of spine
            line(svg, x_zero, by_top - 2, x_zero, by_bot + 2, stroke=INK, width=1.8)
            for mx, my, mcol in tie_markers:
                el(svg, "circle", cx=f"{mx:.1f}", cy=f"{my:.1f}", r="4.8",
                   fill=mcol, stroke=BG, stroke_width="1.5")

        # Bottom tick labels under each column
        y_ticks = y_grid_bottom + 16
        for tk in ticks:
            tx = sx(tk)
            is_ref = math.isclose(tk, 1.0, abs_tol=1e-6)
            pct = round((tk - 1.0) * 100)
            lbl = "C++ 0%" if is_ref else f"{pct:+d}%"
            txt(svg, tx, y_ticks, lbl, size=10.5,
                weight=800 if is_ref else 500, color=INK if is_ref else MUTED,
                anchor="middle", family=MONO)

    if has_break:
        txt(svg, 28, height - 12,
            "// Scale break below −20% compresses extreme checked-math outliers (raster2d) so typical 2–16% differences stay readable.",
            size=10.5, color=MUTED)

    if withheld_wls:
        fy = y_grid_bottom + 26
        rect(svg, 28, fy, width - 56, 68, "#F8FAFC", rx=8, stroke="#E2E8F0", stroke_width=1)
        txt(svg, 44, fy + 22, "Withheld by stability gates (raw measurements retained in report.md):",
            size=12, weight=700, color=INK)
        notes = []
        if "http" in withheld_wls:
            res = summary["results"].get("http/plaintext/4w", {}).get("variants", {})
            vals = [res[n]["rps"]["median"] / 1e6 for n in names if n in res]
            span = f"{min(vals):.2f}–{max(vals):.2f}M req/s" if vals else ""
            notes.append(f"• http: withheld (tail p99 jitter) — 4-worker plaintext reached {span}")
        if "btree" in withheld_wls:
            u64 = (summary["results"].get("btree/ycsb4m-u64") or summary["results"].get("btree/ycsb10m-u64") or {}).get("variants", {})
            k16 = (summary["results"].get("btree/ycsb4m-key16") or summary["results"].get("btree/ycsb10m-key16") or {}).get("variants", {})
            u64_v = [u64[n]["wall_s"]["median"] for n in names if n in u64]
            k16_v = [k16[n]["wall_s"]["median"] for n in names if n in k16]
            span = f"u64 {min(u64_v):.2f}–{max(u64_v):.2f} s, key16 {min(k16_v):.2f}–{max(k16_v):.2f} s"
            notes.append(f"• btree: withheld (split, probe VM core drift) — {span}")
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


def memory_chart(env, summary, names):
    width = 1120
    cases = summary["results"]
    rows = []
    for wl, candidates in PRIMARY_CASE.items():
        match = next((c for c in candidates if c in cases), None)
        if match is not None:
            rows.append((wl, match))

    row_h = 38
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
