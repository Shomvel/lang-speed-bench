"""General SVG 1.1 -> R2D1 converter for raster2d multi-corpus benchmarks."""
from __future__ import annotations

import math
import re
import struct
import xml.etree.ElementTree as ET

# Standard CSS3 / SVG 1.1 named colors (RGB).
NAMED_COLORS: dict[str, tuple[int, int, int]] = {
    "aliceblue": (240, 248, 255), "antiquewhite": (250, 235, 215), "aqua": (0, 255, 255),
    "aquamarine": (127, 255, 212), "azure": (240, 255, 255), "beige": (245, 245, 220),
    "bisque": (255, 228, 196), "black": (0, 0, 0), "blanchedalmond": (255, 235, 205),
    "blue": (0, 0, 255), "blueviolet": (138, 43, 226), "brown": (165, 42, 42),
    "burlywood": (222, 184, 135), "cadetblue": (95, 158, 160), "chartreuse": (127, 255, 0),
    "chocolate": (210, 105, 30), "coral": (255, 127, 80), "cornflowerblue": (100, 149, 237),
    "cornsilk": (255, 248, 220), "crimson": (220, 20, 60), "cyan": (0, 255, 255),
    "darkblue": (0, 0, 139), "darkcyan": (0, 139, 139), "darkgoldenrod": (184, 134, 11),
    "darkgray": (169, 169, 169), "darkgreen": (0, 100, 0), "darkgrey": (169, 169, 169),
    "darkkhaki": (189, 183, 107), "darkmagenta": (139, 0, 139), "darkolivegreen": (85, 107, 47),
    "darkorange": (255, 140, 0), "darkorchid": (153, 50, 204), "darkred": (139, 0, 0),
    "darksalmon": (233, 150, 122), "darkseagreen": (143, 188, 143), "darkslateblue": (72, 61, 139),
    "darkslategray": (47, 79, 79), "darkslategrey": (47, 79, 79), "darkturquoise": (0, 206, 209),
    "darkviolet": (148, 0, 211), "deeppink": (255, 20, 147), "deepskyblue": (0, 191, 255),
    "dimgray": (105, 105, 105), "dimgrey": (105, 105, 105), "dodgerblue": (30, 144, 255),
    "firebrick": (178, 34, 34), "floralwhite": (255, 250, 240), "forestgreen": (34, 139, 34),
    "fuchsia": (255, 0, 255), "gainsboro": (220, 220, 220), "ghostwhite": (248, 248, 255),
    "gold": (255, 215, 0), "goldenrod": (218, 165, 32), "gray": (128, 128, 128),
    "green": (0, 128, 0), "greenyellow": (173, 255, 47), "grey": (128, 128, 128),
    "honeydew": (240, 255, 240), "hotpink": (255, 105, 180), "indianred": (205, 92, 92),
    "indigo": (75, 0, 130), "ivory": (255, 255, 240), "khaki": (240, 230, 140),
    "lavender": (230, 230, 250), "lavenderblush": (255, 240, 245), "lawngreen": (124, 252, 0),
    "lemonchiffon": (255, 250, 205), "lightblue": (173, 216, 230), "lightcoral": (240, 128, 128),
    "lightcyan": (224, 255, 255), "lightgoldenrodyellow": (250, 250, 210), "lightgray": (211, 211, 211),
    "lightgreen": (144, 238, 144), "lightgrey": (211, 211, 211), "lightpink": (255, 182, 193),
    "lightsalmon": (255, 160, 122), "lightseagreen": (32, 178, 170), "lightskyblue": (135, 206, 250),
    "lightslategray": (119, 136, 153), "lightslategrey": (119, 136, 153), "lightsteelblue": (176, 196, 222),
    "lightyellow": (255, 255, 224), "lime": (0, 255, 0), "limegreen": (50, 205, 50),
    "linen": (250, 240, 230), "magenta": (255, 0, 255), "maroon": (128, 0, 0),
    "mediumaquamarine": (102, 205, 170), "mediumblue": (0, 0, 205), "mediumorchid": (186, 85, 211),
    "mediumpurple": (147, 112, 219), "mediumseagreen": (60, 179, 113), "mediumslateblue": (123, 104, 238),
    "mediumspringgreen": (0, 250, 154), "mediumturquoise": (72, 209, 204), "mediumvioletred": (199, 21, 133),
    "midnightblue": (25, 25, 112), "mintcream": (245, 255, 250), "mistyrose": (255, 228, 225),
    "moccasin": (255, 228, 181), "navajowhite": (255, 222, 173), "navy": (0, 0, 128),
    "oldlace": (253, 245, 230), "olive": (128, 128, 0), "olivedrab": (107, 142, 35),
    "orange": (255, 165, 0), "orangered": (255, 69, 0), "orchid": (218, 112, 214),
    "palegoldenrod": (238, 232, 170), "palegreen": (152, 251, 152), "paleturquoise": (175, 238, 238),
    "palevioletred": (219, 112, 147), "papayawhip": (255, 239, 213), "peachpuff": (255, 218, 185),
    "peru": (205, 133, 63), "pink": (255, 192, 203), "plum": (221, 160, 221),
    "powderblue": (176, 224, 230), "purple": (128, 0, 128), "rebeccapurple": (102, 51, 153),
    "red": (255, 0, 0), "rosybrown": (188, 143, 143), "royalblue": (65, 105, 225),
    "saddlebrown": (139, 69, 19), "salmon": (250, 128, 114), "sandybrown": (244, 164, 96),
    "seagreen": (46, 139, 87), "seashell": (255, 245, 238), "sienna": (160, 82, 45),
    "silver": (192, 192, 192), "skyblue": (135, 206, 235), "slateblue": (106, 90, 205),
    "slategray": (112, 128, 144), "slategrey": (112, 128, 144), "snow": (255, 250, 250),
    "springgreen": (0, 255, 127), "steelblue": (70, 130, 180), "tan": (210, 180, 140),
    "teal": (0, 128, 128), "thistle": (216, 191, 216), "tomato": (255, 99, 71),
    "turquoise": (64, 224, 208), "violet": (238, 130, 238), "wheat": (245, 222, 179),
    "white": (255, 255, 255), "whitesmoke": (245, 245, 245), "yellow": (255, 255, 0),
    "yellowgreen": (154, 205, 50),
}

KAPPA = 0.5522847498307936  # 4 * (sqrt(2) - 1) / 3
_NUM_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_CMD_RE = re.compile(r"[MmZzLlHhVvCcSsQqTtAa]")
_SKIP_RE = re.compile(r"[\s,]*")
_TRANSFORM_RE = re.compile(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)")
_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)

_SKIP_TAGS = frozenset({
    "defs", "clipPath", "mask", "pattern", "marker", "symbol", "metadata",
    "title", "desc", "style", "filter", "linearGradient", "radialGradient",
    "solidColor", "script", "text", "tspan", "image", "foreignObject",
})

IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _tag(el: ET.Element) -> str:
    t = el.tag
    return t.rsplit("}", 1)[-1] if "}" in t else t


def _href(el: ET.Element) -> str:
    return (el.attrib.get("href")
            or el.attrib.get("{http://www.w3.org/1999/xlink}href")
            or "").strip()


def _mat_mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _mat_apply(m, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def _parse_transform(spec: str):
    if not spec:
        return IDENTITY
    m = IDENTITY
    for kind, args_s in _TRANSFORM_RE.findall(spec):
        vals = [float(x) for x in _NUM_RE.findall(args_s)]
        if kind == "matrix" and len(vals) >= 6:
            t = tuple(vals[:6])
        elif kind == "translate" and len(vals) >= 1:
            tx = vals[0]
            ty = vals[1] if len(vals) >= 2 else 0.0
            t = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif kind == "scale" and len(vals) >= 1:
            sx = vals[0]
            sy = vals[1] if len(vals) >= 2 else sx
            t = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif kind == "rotate" and len(vals) >= 1:
            rad = math.radians(vals[0])
            cs, sn = math.cos(rad), math.sin(rad)
            rot = (cs, sn, -sn, cs, 0.0, 0.0)
            if len(vals) >= 3:
                cx, cy = vals[1], vals[2]
                t = _mat_mul(_mat_mul((1.0, 0.0, 0.0, 1.0, cx, cy), rot),
                             (1.0, 0.0, 0.0, 1.0, -cx, -cy))
            else:
                t = rot
        elif kind == "skewX" and len(vals) >= 1:
            t = (1.0, 0.0, math.tan(math.radians(vals[0])), 1.0, 0.0, 0.0)
        elif kind == "skewY" and len(vals) >= 1:
            t = (1.0, math.tan(math.radians(vals[0])), 0.0, 1.0, 0.0, 0.0)
        else:
            continue
        m = _mat_mul(m, t)
    return m


def _parse_length(val: str | None, ref: float = 0.0, default: float = 0.0) -> float:
    if not val:
        return default
    s = val.strip()
    m = _NUM_RE.match(s)
    if not m:
        return default
    num = float(m.group(0))
    unit = s[m.end():].strip().lower()
    if unit == "%":
        return num * ref / 100.0
    if unit == "pt":
        return num * 96.0 / 72.0
    if unit == "pc":
        return num * 16.0
    if unit == "mm":
        return num * 96.0 / 25.4
    if unit == "cm":
        return num * 96.0 / 2.54
    if unit == "in":
        return num * 96.0
    return num


def _parse_opacity(val: str | None, default: float = 1.0) -> float:
    if val is None or val == "":
        return default
    s = val.strip()
    if s.lower() == "inherit":
        return default
    m = _NUM_RE.match(s)
    if not m:
        return default
    v = float(m.group(0))
    if s[m.end():].strip() == "%":
        v /= 100.0
    return max(0.0, min(1.0, v))


def _parse_style_decls(style: str) -> dict[str, str]:
    out = {}
    if not style:
        return out
    cleaned = _COMMENT_RE.sub("", style)
    for part in cleaned.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            k = k.strip().lower()
            v = v.strip()
            if v.endswith("!important"):
                v = v[:-10].strip()
            if k:
                out[k] = v
    return out


def _parse_stylesheet(root: ET.Element) -> dict[str, dict[str, str]]:
    rules: dict[str, dict[str, str]] = {}
    for el in root.iter():
        if _tag(el) == "style" and el.text:
            css = _COMMENT_RE.sub("", el.text)
            for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
                sels, body = m.group(1), m.group(2)
                decls = _parse_style_decls(body)
                if not decls:
                    continue
                for sel in sels.split(","):
                    sel = sel.strip()
                    if sel:
                        rules.setdefault(sel, {}).update(decls)
    return rules


def _parse_color(spec: str | None, current_rgb=(0, 0, 0), paints=None) -> tuple[int, int, int, float] | None:
    if spec is None:
        return None
    s = spec.strip()
    if not s:
        return None
    low = s.lower()
    if low == "none":
        return None
    if low == "transparent":
        return (0, 0, 0, 0.0)
    if low == "currentcolor":
        return (*current_rgb, 1.0)
    if low.startswith("url("):
        m = re.search(r"#([^\s)'\"]+)", s)
        if m and paints and m.group(1) in paints:
            return paints[m.group(1)]
        # Fallback color after url(#id) e.g. url(#missing) red
        rest = s.split(")", 1)[-1].strip()
        if rest:
            return _parse_color(rest, current_rgb, paints)
        return None
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3 and all(c in "0123456789abcdefABCDEF" for c in h):
            return (int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16), 1.0)
        if len(h) == 4 and all(c in "0123456789abcdefABCDEF" for c in h):
            return (int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16), int(h[3] * 2, 16) / 255.0)
        if len(h) == 6 and all(c in "0123456789abcdefABCDEF" for c in h):
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
        if len(h) == 8 and all(c in "0123456789abcdefABCDEF" for c in h):
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16) / 255.0)
        return None
    if low.startswith("rgb"):
        m = re.match(r"rgba?\s*\(([^)]+)\)", low)
        if m:
            parts = [p for p in re.split(r"[\s,/]+", m.group(1).strip()) if p]
            if len(parts) >= 3:
                ch = []
                for p in parts[:3]:
                    if p.endswith("%"):
                        v = round(float(p[:-1]) * 2.55)
                    else:
                        v = round(float(p))
                    ch.append(max(0, min(255, v)))
                a = 1.0
                if len(parts) >= 4:
                    a = _parse_opacity(parts[3], 1.0)
                return (ch[0], ch[1], ch[2], a)
        return None
    if low.startswith("hsl"):
        m = re.match(r"hsla?\s*\(([^)]+)\)", low)
        if m:
            parts = [p for p in re.split(r"[\s,/]+", m.group(1).strip()) if p]
            if len(parts) >= 3:
                h_s = parts[0]
                h_deg = float(_NUM_RE.match(h_s).group(0)) if _NUM_RE.match(h_s) else 0.0
                if h_s.endswith("rad"):
                    h_deg = math.degrees(h_deg)
                elif h_s.endswith("turn"):
                    h_deg *= 360.0
                elif h_s.endswith("grad"):
                    h_deg *= 0.9
                s_val = max(0.0, min(1.0, float(parts[1].rstrip("%")) / 100.0))
                l_val = max(0.0, min(1.0, float(parts[2].rstrip("%")) / 100.0))
                h_norm = (h_deg % 360.0) / 60.0
                c = (1.0 - abs(2.0 * l_val - 1.0)) * s_val
                x = c * (1.0 - abs(h_norm % 2.0 - 1.0))
                m0 = l_val - c * 0.5
                if h_norm < 1: r1, g1, b1 = c, x, 0.0
                elif h_norm < 2: r1, g1, b1 = x, c, 0.0
                elif h_norm < 3: r1, g1, b1 = 0.0, c, x
                elif h_norm < 4: r1, g1, b1 = 0.0, x, c
                elif h_norm < 5: r1, g1, b1 = x, 0.0, c
                else: r1, g1, b1 = c, 0.0, x
                a = _parse_opacity(parts[3], 1.0) if len(parts) >= 4 else 1.0
                return (max(0, min(255, round((r1 + m0) * 255))),
                        max(0, min(255, round((g1 + m0) * 255))),
                        max(0, min(255, round((b1 + m0) * 255))), a)
        return None
    if low in NAMED_COLORS:
        return (*NAMED_COLORS[low], 1.0)
    return None


def _collect_paints(root: ET.Element) -> dict[str, tuple[int, int, int, float]]:
    """Map gradient/solidColor ids to their first stop RGBA fallback."""
    grad_els = {}
    paints: dict[str, tuple[int, int, int, float]] = {}
    for el in root.iter():
        t = _tag(el)
        eid = el.attrib.get("id")
        if not eid:
            continue
        if t in ("linearGradient", "radialGradient"):
            grad_els[eid] = el
        elif t == "solidColor":
            st = _parse_style_decls(el.attrib.get("style", ""))
            col_s = st.get("solid-color", el.attrib.get("solid-color", "black"))
            op_s = st.get("solid-opacity", el.attrib.get("solid-opacity", "1"))
            c = _parse_color(col_s)
            if c is not None:
                paints[eid] = (c[0], c[1], c[2], c[3] * _parse_opacity(op_s, 1.0))

    def resolve_grad(eid: str, seen=None):
        if eid in paints:
            return paints[eid]
        seen = seen or set()
        if eid in seen or eid not in grad_els:
            return None
        seen.add(eid)
        el = grad_els[eid]
        fallback_zero = None
        for child in el:
            if _tag(child) == "stop":
                st = _parse_style_decls(child.attrib.get("style", ""))
                col_s = st.get("stop-color", child.attrib.get("stop-color", "black"))
                op_s = st.get("stop-opacity", child.attrib.get("stop-opacity", "1"))
                c = _parse_color(col_s)
                if c is not None:
                    res = (c[0], c[1], c[2], c[3] * _parse_opacity(op_s, 1.0))
                    if res[3] > 0.0:
                        paints[eid] = res
                        return res
                    if fallback_zero is None:
                        fallback_zero = res
        if fallback_zero is not None:
            paints[eid] = fallback_zero
            return fallback_zero
        href = _href(el)
        if href.startswith("#"):
            res = resolve_grad(href[1:], seen)
            if res is not None:
                paints[eid] = res
                return res
        return None

    for eid in list(grad_els):
        resolve_grad(eid)
    return paints


def _arc_to_cubics(x1: float, y1: float, rx: float, ry: float, phi_deg: float,
                   large_arc: int, sweep: int, x2: float, y2: float):
    """W3C SVG 1.1 Appendix F.6.5 / F.6.6 elliptical arc to cubic Bezier segments."""
    if x1 == x2 and y1 == y2:
        return []
    rx, ry = abs(rx), abs(ry)
    if rx < 1e-12 or ry < 1e-12:
        return [[(x2, y2)]]
    phi = math.radians(phi_deg % 360.0)
    cos_p, sin_p = math.cos(phi), math.sin(phi)

    dx2 = (x1 - x2) * 0.5
    dy2 = (y1 - y2) * 0.5
    x1p = cos_p * dx2 + sin_p * dy2
    y1p = -sin_p * dx2 + cos_p * dy2

    # Ensure radii are large enough (F.6.6)
    rx_sq, ry_sq = rx * rx, ry * ry
    x1p_sq, y1p_sq = x1p * x1p, y1p * y1p
    lam = x1p_sq / rx_sq + y1p_sq / ry_sq
    if lam > 1.0:
        s = math.sqrt(lam)
        rx *= s
        ry *= s
        rx_sq, ry_sq = rx * rx, ry * ry

    denom = rx_sq * y1p_sq + ry_sq * x1p_sq
    if denom < 1e-18:
        return [[(x2, y2)]]
    num = max(0.0, rx_sq * ry_sq - denom)
    coef = math.sqrt(num / denom)
    if large_arc == sweep:
        coef = -coef
    cxp = coef * (rx * y1p / ry)
    cyp = coef * (-ry * x1p / rx)

    cx = cos_p * cxp - sin_p * cyp + (x1 + x2) * 0.5
    cy = sin_p * cxp + cos_p * cyp + (y1 + y2) * 0.5

    def vec_angle(ux, uy, vx, vy):
        dot = ux * vx + uy * vy
        mag = math.hypot(ux, uy) * math.hypot(vx, vy)
        if mag < 1e-18:
            return 0.0
        ang = math.acos(max(-1.0, min(1.0, dot / mag)))
        return -ang if (ux * vy - uy * vx) < 0.0 else ang

    ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
    vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
    theta1 = vec_angle(1.0, 0.0, ux, uy)
    dtheta = vec_angle(ux, uy, vx, vy)
    if not sweep and dtheta > 0.0:
        dtheta -= 2.0 * math.pi
    elif sweep and dtheta < 0.0:
        dtheta += 2.0 * math.pi

    n_segs = max(1, int(math.ceil(abs(dtheta) / (math.pi * 0.5))))
    delta = dtheta / n_segs
    alpha = (4.0 / 3.0) * math.tan(delta * 0.25)

    cubics = []
    t = theta1
    for i in range(n_segs):
        t2 = t + delta
        c1, s1 = math.cos(t), math.sin(t)
        c2, s2 = math.cos(t2), math.sin(t2)
        p1x, p1y = c1 - alpha * s1, s1 + alpha * c1
        p2x, p2y = c2 + alpha * s2, s2 - alpha * c2

        def to_xy(ex, ey):
            return (
                cos_p * rx * ex - sin_p * ry * ey + cx,
                sin_p * rx * ex + cos_p * ry * ey + cy,
            )

        cp1 = to_xy(p1x, p1y)
        cp2 = to_xy(p2x, p2y)
        ep = (x2, y2) if i == n_segs - 1 else to_xy(c2, s2)
        cubics.append([cp1, cp2, ep])
        t = t2
    return cubics


def parse_svg_path(d: str) -> list[tuple[tuple[float, float], list[list[tuple[float, float]]]]]:
    """Parse SVG 1.1 path data into closed subpaths of lines (1 pt) and cubics (3 pts)."""
    subpaths = []
    n = len(d)
    pos = 0

    def skip_ws():
        nonlocal pos
        m = _SKIP_RE.match(d, pos)
        if m:
            pos = m.end()

    def read_num() -> float | None:
        nonlocal pos
        skip_ws()
        m = _NUM_RE.match(d, pos)
        if not m:
            return None
        pos = m.end()
        return float(m.group(0))

    def read_flag() -> int | None:
        nonlocal pos
        skip_ws()
        if pos < n and d[pos] in "01":
            v = int(d[pos])
            pos += 1
            return v
        return None

    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    segs: list[list[tuple[float, float]]] = []
    has_subpath = False
    last_cmd = ""
    last_cubic_cp = None
    last_quad_cp = None
    cmd = ""

    def finish_subpath():
        nonlocal segs, has_subpath, cur
        if has_subpath and segs:
            if cur != start:
                segs.append([start])
            subpaths.append((start, segs))
        segs = []
        has_subpath = False

    while pos < n:
        skip_ws()
        if pos >= n:
            break
        m = _CMD_RE.match(d, pos)
        if m:
            cmd = m.group(0)
            pos = m.end()
        elif not cmd:
            break

        if cmd in ("Z", "z"):
            if has_subpath:
                if cur != start:
                    segs.append([start])
                if segs:
                    subpaths.append((start, segs))
                cur = start
                segs = []
                has_subpath = False
            last_cmd = cmd
            last_cubic_cp = None
            last_quad_cp = None
            cmd = ""
            continue

        if cmd in ("M", "m"):
            x = read_num()
            y = read_num()
            if x is None or y is None:
                break
            finish_subpath()
            if cmd == "m":
                cur = (cur[0] + x, cur[1] + y)
            else:
                cur = (x, y)
            start = cur
            has_subpath = True
            last_cmd = cmd
            last_cubic_cp = None
            last_quad_cp = None
            cmd = "l" if cmd == "m" else "L"
        elif cmd in ("L", "l"):
            x = read_num()
            y = read_num()
            if x is None or y is None:
                break
            if not has_subpath:
                start = cur
                has_subpath = True
            nxt = (cur[0] + x, cur[1] + y) if cmd == "l" else (x, y)
            segs.append([nxt])
            cur = nxt
            last_cmd = cmd
            last_cubic_cp = None
            last_quad_cp = None
        elif cmd in ("H", "h"):
            x = read_num()
            if x is None:
                break
            if not has_subpath:
                start = cur
                has_subpath = True
            nxt = (cur[0] + x, cur[1]) if cmd == "h" else (x, cur[1])
            segs.append([nxt])
            cur = nxt
            last_cmd = cmd
            last_cubic_cp = None
            last_quad_cp = None
        elif cmd in ("V", "v"):
            y = read_num()
            if y is None:
                break
            if not has_subpath:
                start = cur
                has_subpath = True
            nxt = (cur[0], cur[1] + y) if cmd == "v" else (cur[0], y)
            segs.append([nxt])
            cur = nxt
            last_cmd = cmd
            last_cubic_cp = None
            last_quad_cp = None
        elif cmd in ("C", "c"):
            vals = [read_num() for _ in range(6)]
            if any(v is None for v in vals):
                break
            if not has_subpath:
                start = cur
                has_subpath = True
            x1, y1, x2, y2, x, y = vals
            if cmd == "c":
                p1 = (cur[0] + x1, cur[1] + y1)
                p2 = (cur[0] + x2, cur[1] + y2)
                p3 = (cur[0] + x, cur[1] + y)
            else:
                p1, p2, p3 = (x1, y1), (x2, y2), (x, y)
            segs.append([p1, p2, p3])
            last_cubic_cp = p2
            last_quad_cp = None
            cur = p3
            last_cmd = cmd
        elif cmd in ("S", "s"):
            vals = [read_num() for _ in range(4)]
            if any(v is None for v in vals):
                break
            if not has_subpath:
                start = cur
                has_subpath = True
            x2, y2, x, y = vals
            if last_cmd in ("C", "c", "S", "s") and last_cubic_cp is not None:
                p1 = (2.0 * cur[0] - last_cubic_cp[0], 2.0 * cur[1] - last_cubic_cp[1])
            else:
                p1 = cur
            if cmd == "s":
                p2 = (cur[0] + x2, cur[1] + y2)
                p3 = (cur[0] + x, cur[1] + y)
            else:
                p2, p3 = (x2, y2), (x, y)
            segs.append([p1, p2, p3])
            last_cubic_cp = p2
            last_quad_cp = None
            cur = p3
            last_cmd = cmd
        elif cmd in ("Q", "q"):
            vals = [read_num() for _ in range(4)]
            if any(v is None for v in vals):
                break
            if not has_subpath:
                start = cur
                has_subpath = True
            qx, qy, x, y = vals
            if cmd == "q":
                q1 = (cur[0] + qx, cur[1] + qy)
                p2 = (cur[0] + x, cur[1] + y)
            else:
                q1, p2 = (qx, qy), (x, y)
            cp1 = (cur[0] + (2.0 / 3.0) * (q1[0] - cur[0]), cur[1] + (2.0 / 3.0) * (q1[1] - cur[1]))
            cp2 = (p2[0] + (2.0 / 3.0) * (q1[0] - p2[0]), p2[1] + (2.0 / 3.0) * (q1[1] - p2[1]))
            segs.append([cp1, cp2, p2])
            last_quad_cp = q1
            last_cubic_cp = None
            cur = p2
            last_cmd = cmd
        elif cmd in ("T", "t"):
            vals = [read_num() for _ in range(2)]
            if any(v is None for v in vals):
                break
            if not has_subpath:
                start = cur
                has_subpath = True
            x, y = vals
            if last_cmd in ("Q", "q", "T", "t") and last_quad_cp is not None:
                q1 = (2.0 * cur[0] - last_quad_cp[0], 2.0 * cur[1] - last_quad_cp[1])
            else:
                q1 = cur
            p2 = (cur[0] + x, cur[1] + y) if cmd == "t" else (x, y)
            cp1 = (cur[0] + (2.0 / 3.0) * (q1[0] - cur[0]), cur[1] + (2.0 / 3.0) * (q1[1] - cur[1]))
            cp2 = (p2[0] + (2.0 / 3.0) * (q1[0] - p2[0]), p2[1] + (2.0 / 3.0) * (q1[1] - p2[1]))
            segs.append([cp1, cp2, p2])
            last_quad_cp = q1
            last_cubic_cp = None
            cur = p2
            last_cmd = cmd
        elif cmd in ("A", "a"):
            rx = read_num()
            ry = read_num()
            rot = read_num()
            laf = read_flag()
            sf = read_flag()
            x = read_num()
            y = read_num()
            if any(v is None for v in (rx, ry, rot, laf, sf, x, y)):
                break
            if not has_subpath:
                start = cur
                has_subpath = True
            nxt = (cur[0] + x, cur[1] + y) if cmd == "a" else (x, y)
            segs.extend(_arc_to_cubics(cur[0], cur[1], rx, ry, rot, laf, sf, nxt[0], nxt[1]))
            cur = nxt
            last_cmd = cmd
            last_cubic_cp = None
            last_quad_cp = None
        else:
            break

    finish_subpath()
    return subpaths


def _ellipse_subpath(cx: float, cy: float, rx: float, ry: float):
    kx, ky = KAPPA * rx, KAPPA * ry
    start = (cx + rx, cy)
    segs = [
        [(cx + rx, cy + ky), (cx + kx, cy + ry), (cx, cy + ry)],
        [(cx - kx, cy + ry), (cx - rx, cy + ky), (cx - rx, cy)],
        [(cx - rx, cy - ky), (cx - kx, cy - ry), (cx, cy - ry)],
        [(cx + kx, cy - ry), (cx + rx, cy - ky), (cx + rx, cy)],
    ]
    return [(start, segs)]


def _rect_subpath(x: float, y: float, w: float, h: float, rx: float, ry: float):
    if w <= 0.0 or h <= 0.0:
        return []
    rx = min(max(rx, 0.0), w * 0.5)
    ry = min(max(ry, 0.0), h * 0.5)
    if rx == 0.0 and ry == 0.0:
        start = (x, y)
        return [(start, [[(x + w, y)], [(x + w, y + h)], [(x, y + h)], [start]])]
    kx, ky = rx * (1.0 - KAPPA), ry * (1.0 - KAPPA)
    start = (x + rx, y)
    segs = [
        [(x + w - rx, y)],
        [(x + w - kx, y), (x + w, y + ky), (x + w, y + ry)],
        [(x + w, y + h - ry)],
        [(x + w, y + h - ky), (x + w - kx, y + h), (x + w - rx, y + h)],
        [(x + rx, y + h)],
        [(x + kx, y + h), (x, y + h - ky), (x, y + h - ry)],
        [(x, y + ry)],
        [(x, y + ky), (x + kx, y), start],
    ]
    return [(start, segs)]


def _poly_subpath(points_s: str):
    vals = [float(v) for v in _NUM_RE.findall(points_s or "")]
    n = len(vals) // 2
    if n < 3:
        return []
    pts = [(vals[2 * i], vals[2 * i + 1]) for i in range(n)]
    start = pts[0]
    segs = [[p] for p in pts[1:]]
    if pts[-1] != start:
        segs.append([start])
    return [(start, segs)]


def encode_r2d1(w: int, h: int, paths) -> bytes:
    buf = bytearray(struct.pack("<4sHHI", b"R2D1", w, h, len(paths)))
    for rgba, start, segments in paths:
        if segments and segments[-1][-1] != start:
            raise ValueError("expected a closed path")
        buf.extend(struct.pack("<4sIHH", rgba, len(segments), *start))
        for pts in segments:
            buf.append(len(pts))
            for point in pts:
                if not (0 <= point[0] <= w * 16 and 0 <= point[1] <= h * 16):
                    raise ValueError("control point outside canvas")
                buf.extend(struct.pack("<HH", *point))
    return bytes(buf)


def svg_to_r2d1(data: bytes, width: int, height: int) -> tuple[bytes, dict]:
    """Convert an SVG document into an R2D1 binary scene of size width x height."""
    if not (1 <= width <= 1024 and 1 <= height <= 1024 and width % 16 == 0 and height % 16 == 0):
        raise ValueError("invalid R2D1 dimensions")
    cleaned = data.lstrip(b"\xef\xbb\xbf \t\r\n")
    root = ET.fromstring(cleaned)
    paints = _collect_paints(root)
    css_rules = _parse_stylesheet(root)
    id_map = {el.attrib["id"]: el for el in root.iter() if "id" in el.attrib}

    vb_raw = root.attrib.get("viewBox", "")
    vb_vals = [float(x) for x in _NUM_RE.findall(vb_raw)]
    if len(vb_vals) >= 4 and vb_vals[2] > 0.0 and vb_vals[3] > 0.0:
        vx, vy, vw, vh = vb_vals[:4]
        has_vb = True
    else:
        rw = _parse_length(root.attrib.get("width"), 0.0, 0.0)
        rh = _parse_length(root.attrib.get("height"), 0.0, 0.0)
        if rw > 0.0 and rh > 0.0:
            vx, vy, vw, vh = 0.0, 0.0, rw, rh
            has_vb = True
        else:
            vx, vy, vw, vh = 0.0, 0.0, 100.0, 100.0
            has_vb = False

    # Collected world-space shapes: (rgba_bytes, start_xy, segs_xy)
    raw_shapes: list[tuple[bytes, tuple[float, float], list[list[tuple[float, float]]]]] = []

    def el_props(el: ET.Element) -> dict[str, str]:
        props: dict[str, str] = {}
        t = _tag(el)
        if t in css_rules:
            props.update(css_rules[t])
        for cls in el.attrib.get("class", "").split():
            if "." + cls in css_rules:
                props.update(css_rules["." + cls])
        eid = el.attrib.get("id")
        if eid and "#" + eid in css_rules:
            props.update(css_rules["#" + eid])
        for k in ("fill", "fill-opacity", "opacity", "color", "display", "visibility"):
            if k in el.attrib:
                props[k] = el.attrib[k]
        if "style" in el.attrib:
            props.update(_parse_style_decls(el.attrib["style"]))
        return props

    def walk(el: ET.Element, ctm, fill_spec: str, fill_op: float, group_op: float,
             cur_rgb: tuple[int, int, int], visible: bool, depth: int = 0,
             use_stack: frozenset[str] = frozenset()):
        if depth > 32:
            return
        t = _tag(el)
        if t in _SKIP_TAGS:
            return
        eid = el.attrib.get("id")
        if eid and eid in use_stack:
            return
        next_stack = use_stack | {eid} if eid else use_stack
        props = el_props(el)
        if props.get("display", "").strip().lower() == "none":
            return
        vis = visible
        v_attr = props.get("visibility", "").strip().lower()
        if v_attr in ("hidden", "collapse"):
            vis = False
        elif v_attr == "visible":
            vis = True

        if "color" in props and props["color"].strip().lower() != "inherit":
            c = _parse_color(props["color"], cur_rgb, paints)
            if c is not None:
                cur_rgb = c[:3]
        if "fill" in props and props["fill"].strip().lower() != "inherit":
            fill_spec = props["fill"]
        if "fill-opacity" in props and props["fill-opacity"].strip().lower() != "inherit":
            fill_op = _parse_opacity(props["fill-opacity"], fill_op)
        if "opacity" in props:
            group_op = group_op * _parse_opacity(props["opacity"], 1.0)
        if group_op <= 0.0:
            return

        if "transform" in el.attrib:
            ctm = _mat_mul(ctm, _parse_transform(el.attrib["transform"]))

        if t == "use":
            href = _href(el)
            if href.startswith("#"):
                tid = href[1:]
                if tid in id_map and tid not in next_stack:
                    ux = _parse_length(el.attrib.get("x"), vw, 0.0)
                    uy = _parse_length(el.attrib.get("y"), vh, 0.0)
                    uctm = _mat_mul(ctm, (1.0, 0.0, 0.0, 1.0, ux, uy)) if (ux or uy) else ctm
                    target = id_map[tid]
                    if _tag(target) == "symbol":
                        for ch in target:
                            walk(ch, uctm, fill_spec, fill_op, group_op, cur_rgb, vis, depth + 1, next_stack | {tid})
                    else:
                        walk(target, uctm, fill_spec, fill_op, group_op, cur_rgb, vis, depth + 1, next_stack)
            return

        if t in ("svg", "g", "a", "switch"):
            if t == "svg" and depth > 0:
                sx = _parse_length(el.attrib.get("x"), vw, 0.0)
                sy = _parse_length(el.attrib.get("y"), vh, 0.0)
                if sx or sy:
                    ctm = _mat_mul(ctm, (1.0, 0.0, 0.0, 1.0, sx, sy))
            for ch in el:
                walk(ch, ctm, fill_spec, fill_op, group_op, cur_rgb, vis, depth + 1, next_stack)
            return

        if not vis:
            return

        parsed_color = _parse_color(fill_spec, cur_rgb, paints)
        if parsed_color is None:
            return
        r, g, b, ca = parsed_color
        alpha = max(0, min(255, round(ca * fill_op * group_op * 255.0)))
        if alpha == 0:
            return
        rgba = bytes((r, g, b, alpha))

        subpaths = []
        if t == "path":
            d = el.attrib.get("d", "")
            if d:
                subpaths = parse_svg_path(d)
        elif t == "rect":
            x = _parse_length(el.attrib.get("x"), vw, 0.0)
            y = _parse_length(el.attrib.get("y"), vh, 0.0)
            rw = _parse_length(el.attrib.get("width"), vw, 0.0)
            rh = _parse_length(el.attrib.get("height"), vh, 0.0)
            rx_s = el.attrib.get("rx")
            ry_s = el.attrib.get("ry")
            rx = _parse_length(rx_s, vw, -1.0) if rx_s is not None else -1.0
            ry = _parse_length(ry_s, vh, -1.0) if ry_s is not None else -1.0
            if rx < 0.0 and ry < 0.0:
                rx = ry = 0.0
            elif rx < 0.0:
                rx = ry
            elif ry < 0.0:
                ry = rx
            subpaths = _rect_subpath(x, y, rw, rh, rx, ry)
        elif t == "circle":
            cx = _parse_length(el.attrib.get("cx"), vw, 0.0)
            cy = _parse_length(el.attrib.get("cy"), vh, 0.0)
            rad = _parse_length(el.attrib.get("r"), math.hypot(vw, vh) / math.sqrt(2.0), 0.0)
            if rad > 0.0:
                subpaths = _ellipse_subpath(cx, cy, rad, rad)
        elif t == "ellipse":
            cx = _parse_length(el.attrib.get("cx"), vw, 0.0)
            cy = _parse_length(el.attrib.get("cy"), vh, 0.0)
            rx = _parse_length(el.attrib.get("rx"), vw, 0.0)
            ry = _parse_length(el.attrib.get("ry"), vh, 0.0)
            if rx > 0.0 and ry > 0.0:
                subpaths = _ellipse_subpath(cx, cy, rx, ry)
        elif t in ("polygon", "polyline"):
            subpaths = _poly_subpath(el.attrib.get("points", ""))

        for sp_start, sp_segs in subpaths:
            t_start = _mat_apply(ctm, *sp_start)
            t_segs = [[_mat_apply(ctm, *pt) for pt in seg] for seg in sp_segs]
            raw_shapes.append((rgba, t_start, t_segs))

    walk(root, IDENTITY, "black", 1.0, 1.0, (0, 0, 0), True, 0)

    if not has_vb and raw_shapes:
        xs, ys = [], []
        for _, st, segs in raw_shapes:
            xs.append(st[0])
            ys.append(st[1])
            for seg in segs:
                for px, py in seg:
                    xs.append(px)
                    ys.append(py)
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        vx, vy = min_x, min_y
        vw = max(1e-6, max_x - min_x)
        vh = max(1e-6, max_y - min_y)

    pad = 16.0
    max_x_q4 = width * 16
    max_y_q4 = height * 16
    avail_w = max_x_q4 - 2.0 * pad
    avail_h = max_y_q4 - 2.0 * pad
    scale = min(avail_w / vw, avail_h / vh)
    ox = pad + (avail_w - vw * scale) * 0.5 - vx * scale
    oy = pad + (avail_h - vh * scale) * 0.5 - vy * scale

    def project(pt: tuple[float, float]) -> tuple[int, int]:
        qx = round(pt[0] * scale + ox)
        qy = round(pt[1] * scale + oy)
        if qx < 0:
            qx = 0
        elif qx > max_x_q4:
            qx = max_x_q4
        if qy < 0:
            qy = 0
        elif qy > max_y_q4:
            qy = max_y_q4
        return (qx, qy)

    paths = []
    n_cubics = 0
    n_lines = 0
    n_alpha = 0
    for rgba, st, segs in raw_shapes:
        if len(paths) >= 65535:
            break
        q_start = project(st)
        q_segs = []
        prev = q_start
        ys_seen = {q_start[1]}
        xs_seen = {q_start[0]}
        for seg in segs:
            q_pts = [project(p) for p in seg]
            if len(q_pts) == 1 and q_pts[0] == prev:
                continue
            if len(q_pts) == 3 and q_pts[0] == prev and q_pts[1] == prev and q_pts[2] == prev:
                continue
            q_segs.append(q_pts)
            for p in q_pts:
                xs_seen.add(p[0])
                ys_seen.add(p[1])
            prev = q_pts[-1]
        if not q_segs:
            continue
        if prev != q_start:
            q_segs.append([q_start])
        if len(q_segs) > 65535 or len(xs_seen) < 2 or len(ys_seen) < 2:
            continue
        for seg in q_segs:
            if len(seg) == 3:
                n_cubics += 1
            else:
                n_lines += 1
        if rgba[3] < 255:
            n_alpha += 1
        paths.append((rgba, q_start, q_segs))

    blob = encode_r2d1(width, height, paths)
    stats = {
        "paths": len(paths),
        "lines": n_lines,
        "cubics": n_cubics,
        "alpha_paths": n_alpha,
        "bytes": len(blob),
    }
    return blob, stats
