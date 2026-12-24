"""Ghostscript Tiger control paths and a direct scanline reference rasterizer."""
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import re
import struct
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

URL = "https://upload.wikimedia.org/wikipedia/commons/f/fd/Ghostscript_Tiger.svg"
SOURCE = "5211e169283f43ab8ad7ea7998d917d5fbb3c568ac85c1a0217e86792822684d"
INPUTS = {
    "tiger": "5dc961d70814d458872ffc18e39c07a28aa2e670d9769e7d18091cb097004dda",
    "cross": "3619ffacbf4b1fba918cc94dcb5e86617fd46712d2ffdb5ffc7398c125ddf86b",
}
SIZE = 960


def commands(d):
    """Convert this SVG's relative commands to absolute line/cubic control points."""
    tokens = re.findall(r"[a-zA-Z]|[-+]?(?:\d+\.?\d*|\.\d+)", d)
    point = (Decimal(0), Decimal(0))
    control = None
    i = 0
    while i < len(tokens):
        if tokens[i].isalpha():
            op = tokens[i]
            i += 1
        if op == "z":
            if i != len(tokens):
                raise ValueError("unexpected subpath")
            if point != start:
                yield [start]
            return
        width = {"m": 2, "M": 2, "l": 2, "L": 2, "v": 1, "s": 4, "c": 6}[op]
        values = list(map(Decimal, tokens[i:i + width]))
        i += width
        if op == "v":
            values.insert(0, Decimal(0))
        pts = list(zip(values[::2], values[1::2]))
        x, y = point
        if op.islower():
            pts = [(x + a, y + b) for a, b in pts]
        if op in ("m", "M"):
            start = pts[0]
            op = "l" if op == "m" else "L"
        elif op == "s":
            pts.insert(0, (2 * x - control[0], 2 * y - control[1]) if control else point)
        point = pts[-1]
        control = pts[1] if len(pts) == 3 else None
        yield pts
    raise ValueError("expected a closed fill path")


def encode(w, h, paths):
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


def convert(data):
    if sha256(data).hexdigest() != SOURCE:
        raise ValueError("unexpected Ghostscript Tiger source")
    scene = ET.fromstring(data)[0]
    a, b, c, d, e, f = map(Decimal, scene.attrib["transform"][7:-1].split(","))

    def project(pair):
        x, y = pair
        scale = Decimal(16 * SIZE) / 900
        return (round((a * x + c * y + e) * scale) + 512,
                round((b * x + d * y + f) * scale) + 512)

    paths = []
    for group in scene:
        if "fill" not in group.attrib:
            continue
        rgb = group.attrib["fill"][1:]
        if len(rgb) == 3:
            rgb = "".join(x * 2 for x in rgb)
        color = bytes.fromhex(rgb + "ff")
        path = commands(group[0].attrib["d"])
        start = project(next(path)[0])
        segments = [[project(p) for p in cmd] for cmd in path]
        paths.append((color, start, segments))
    if len(paths) != 227:
        raise ValueError("unexpected number of closed fills")
    return encode(SIZE + 64, SIZE + 64, paths)


def small_scene():
    return encode(32, 32, [
        (bytes((240, 20, 0, 150)), (32, 32),
         [[(480, 32)], [(480, 480)], [(32, 480)], [(32, 32)]]),
        (bytes((10, 120, 230, 200)), (0, 256),
         [[(128, 0), (384, 0), (512, 256)], [(128, 512), (384, 512), (0, 256)]]),
        (bytes((30, 220, 65, 255)), (130, 2),
         [[(386, 510)], [(130, 510)], [(386, 2)], [(130, 2)]])
    ])


def prepare(root: Path) -> None:
    source = root / "Ghostscript_Tiger.svg"
    if source.exists():
        data = source.read_bytes()
    else:
        request = Request(URL, headers={"User-Agent": "lang-speed-bench/1.0"})
        with urlopen(request, timeout=120) as response:
            data = response.read()
    for name, scene in (("tiger", convert(data)), ("cross", small_scene())):
        if sha256(scene).hexdigest() != INPUTS[name]:
            raise ValueError("unexpected raster fixture: " + name)
        (root / (name + ".bin")).write_bytes(scene)
    if not source.exists():
        source.write_bytes(data)


def cases(root: Path) -> list[dict]:
    return [dict(name="raster2d/" + name, mode="fill", file=name + ".bin",
                 sha256=digest, cores=1, hot=["blend_tiles", "rasterize", "raster2d"],
                 timed=name == "tiger") for name, digest in INPUTS.items()]


def flatten(start, segments):
    """Integer Bernstein polynomials, independent of the FP32 de Casteljau kernel."""
    yield start
    for points in segments:
        if len(points) == 3:
            for t in range(1, 8):
                s = 8 - t
                weights = (s ** 3, 3 * s * s * t, 3 * s * t * t, t ** 3)
                yield tuple((sum(w * x for w, x in zip(weights, cols)) + 256) // 512
                            for cols in zip(start, *points))
        start = points[-1]
        yield start


def sample_rows(vertices):
    """Intersect each edge with all sample rows directly; no buckets or active list."""
    rows = defaultdict(list)
    a = next(vertices)
    for b in vertices:
        (x0, y0), (x1, y1) = sorted((a, b), key=lambda p: p[1])
        sign = 1 if a[1] < b[1] else -1
        for y in range(y0 // 4, y1 // 4 + 1):
            sy = y * 4 + 2
            if y0 <= sy < y1:
                dy = y1 - y0
                num = (y1 - sy) * x0 + (sy - y0) * x1
                rows[y].append(((num // dy + 2) // 4, sign))
        a = b
    return rows


def reference(raw):
    """Untiled scanlines, sparse per-pixel sample counts and direct source-over."""
    pos = 0

    def read(fmt):
        nonlocal pos
        fmt = "<" + fmt
        values = struct.unpack_from(fmt, raw, pos)
        pos += struct.calcsize(fmt)
        return values

    magic, w, h, count = read("4sHHI")
    if magic != b"R2D1":
        raise ValueError("bad raster header")
    frame = bytearray(w * h * 4)
    for _ in range(count):
        color, n, x, y = read("4sIHH")
        segments = [[read("HH") for _ in range(read("B")[0])] for _ in range(n)]
        rows = sample_rows(flatten((x, y), segments))
        for py in {sy // 4 for sy in rows}:
            samples = defaultdict(int)
            for sy in range(4 * py, 4 * py + 4):
                winding = 0
                prev = 0
                for end, sign in sorted(rows.get(sy, ())):
                    if winding:
                        for sx in range(prev, end):
                            samples[sx // 4] += 1
                    winding += sign
                    prev = end
                if winding:
                    raise ValueError("open fill")
            for px, hits in samples.items():
                alpha = (color[3] * hits + 8) // 16
                for channel, source in enumerate((*color[:3], 255)):
                    i = 4 * (py * w + px) + channel
                    frame[i] = (frame[i] * (255 - alpha) + source * alpha + 127) // 255
    if pos != len(raw):
        raise ValueError("trailing raster data")
    return bytes(frame)


def oracle(root: Path, case: dict) -> bytes:
    raw = (root / case["file"]).read_bytes()
    if sha256(raw).hexdigest() != INPUTS[Path(case["file"]).stem]:
        raise ValueError("raster input digest mismatch")
    return reference(raw)
