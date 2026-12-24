"""Differential edge cases against an ordinary queue; usage: verify.py BIN ..."""
import os
from pathlib import Path
import random
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench import _pack, _reference


def graphs():
    # Fan in from all four lanes onto the same new vertices. Sparse padding
    # keeps the early levels in top-down mode despite the shared targets.
    pairs = [(0, i) for i in range(1, 5)]
    pairs += [(i, v) for i in range(1, 5) for v in range(5, 60)]
    pairs += [(u, u + 1) for u in range(60, 4000)]
    yield _pack(4001, [(u << 32) | v for u, v in sorted(pairs)], [0, 4000])
    yield _pack(1, [], [0])
    # A wide pull frontier grows every lane past 256 entries. Alternate
    # center, leaf and isolated roots, including repeats at the 64-root limit,
    # so stale marks, batches or queued work cannot pass unnoticed.
    yield _pack(2050, list(range(1, 2049)), [0, 2049, 1, 2048] * 16)
    rng = random.Random(205)
    for n in [63, 64, 65, 257]:
        edges = {(a << 32) | b for a in range(n) for b in range(a + 1, n) if rng.randrange(12) == 0}
        yield _pack(n, sorted(edges), [n-1, 0, n//2])


def invalid():
    good = _pack(3, [1, (1 << 32) | 2], [0])
    yield good[:-1]
    yield good + b"\x00"
    for i, replacement in [(0, 0), (1, 0), (2, 0), (3, 65), (4, 3),
                           (5, 1), (7, 0), (8, 3), (9, 3), (12, 3)]:
        b = bytearray(good)
        struct.pack_into("<I", b, 4 * i, replacement)
        yield b


def check(binary, mode, path, expected):
    env = dict(os.environ, BLOOD_THREADS="4" if mode.startswith("4") else "1")
    p = subprocess.run([binary, "bfs", mode, path], env=env, capture_output=True, timeout=30)
    ok = (p.returncode == 0 and p.stdout == expected) if expected is not None else p.returncode > 0 and not p.stdout
    if not ok or p.stderr:
        raise RuntimeError((binary, mode, path.name, p.returncode, p.stdout[:60], p.stderr[:300]))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: verify.py BIN ...")
    with TemporaryDirectory(dir=".") as tmp:
        d = Path(tmp).resolve().relative_to(Path.cwd())
        for i, data in enumerate(graphs()):
            path = Path(d) / f"{i}.csr"
            path.write_bytes(data)
            expected = _reference(data)
            for binary in sys.argv[1:]:
                check(binary, "decode", path, data[:16])
                for mode in ("1t", "4t"):
                    check(binary, mode, path, expected)
                    check(binary, mode + "x8", path, expected * 8)
                if i == 0:
                    check(binary, "4tx7", path, None)
        for i, data in enumerate(invalid()):
            path = Path(d) / f"invalid-{i}.csr"
            path.write_bytes(data)
            for binary in sys.argv[1:]:
                for mode in ("1t", "decode", "4tx8"):
                    check(binary, mode, path, None)
