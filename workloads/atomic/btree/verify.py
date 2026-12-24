"""Run small reference traces, split/merge boundaries and invalid files."""
from pathlib import Path
import random
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench import _reference, _trace, PUT, ERASE, GET, SCAN


def traces():
    for n in (1, 15, 16, 31, 32, 33, 255, 256, 257, 511, 512, 513, 12_000):
        yield _trace(n, n, collapse=True)
    rng = random.Random(31)
    for n in (37, 211, 1025, 4500):
        names = list(range(n))
        rng.shuffle(names)
        events = []
        for _ in range(4*n):
            rank = rng.randrange(n)
            for op in (rng.choice([PUT, ERASE]), GET, SCAN):
                events.append((op << 28) | rank)
        yield struct.pack(f"<4s5I{n + len(events)}I", b"BT32", n, 0, 0, 0, len(events), *names, *events)


def invalid():
    raw = _trace(64, 200)
    yield raw[:10]
    yield raw + b"\0"
    for index, value in [(0, 0), (1, 0), (2, 1), (6, 64), (71, 0x40000000), (70, 0x0fffffff)]:
        broken = bytearray(raw)
        struct.pack_into("<I", broken, index * 4, value)
        yield broken
    yield raw[:24] + raw[28:32] + raw[28:]


def check(binary, mode, path, expected):
    p = subprocess.run([binary, "btree", mode, path], capture_output=True, timeout=60)
    ok = (p.returncode == 0 and p.stdout == expected) if expected is not None else p.returncode > 0 and not p.stdout
    if not ok or p.stderr:
        raise RuntimeError((binary, mode, path.name, p.returncode, p.stdout.hex(), p.stderr[:300]))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: verify.py BIN ...")
    with TemporaryDirectory(dir=".") as tmp:
        d = Path(tmp).resolve().relative_to(Path.cwd())
        for i, data in enumerate(traces()):
            path = d / f"{i}.bin"
            path.write_bytes(data)
            expected = _reference(data)
            for binary in sys.argv[1:]:
                for mode in ("u64", "key16"):
                    check(binary, mode, path, expected)
        for i, data in enumerate(invalid()):
            path = d / f"invalid-{i}.bin"
            path.write_bytes(data)
            for binary in sys.argv[1:]:
                for mode in ("u64", "key16"):
                    check(binary, mode, path, None)
