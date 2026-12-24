"""Offline pixel differential checks on complete workload drivers."""
import argparse
from pathlib import Path
from random import Random
import subprocess
import tempfile

from bench import encode, reference, small_scene


def check(binaries, root, name, scene, valid=True):
    (root / "scene.bin").write_bytes(scene)
    expected = reference(scene) if valid else b""
    for binary in binaries:
        command = [binary, "raster2d", "fill", "scene.bin"]
        p = subprocess.run(command, cwd=root, capture_output=True, timeout=10)
        if p.stderr or (p.returncode != 0 if valid else p.returncode <= 0):
            raise ValueError(f"{binary}: exit {p.returncode} on {name}, {p.stderr[:200]!r}")
        if p.stdout != expected:
            offset = next((i for i, (a, b) in enumerate(zip(p.stdout, expected)) if a != b),
                          min(len(p.stdout), len(expected)))
            raise ValueError(f"{binary}: byte {offset} differs on {name}")


def scenes(rng, count):
    yield encode(16, 16, [])
    color = bytes((15, 80, 201, 127))
    origin = (0, 0)
    yield encode(16, 16, [(color, origin, []), (color, origin, [[origin]])])
    # Entire canvas, twice in the same winding, then twice in opposite directions.
    loop = [[(256, 0)], [(256, 256)], [(0, 256)], [origin]]
    yield encode(16, 16, [(color, origin, loop * 2)])
    yield encode(16, 16, [(color, origin, loop + loop[-2::-1] + [[origin]])])
    # Crossings on sample centers; maximum Q4 coordinates in either dimension.
    for w, h in ((1024, 16), (16, 1024)):
        yield encode(w, h, [(color, (2, 2), [
            [(w * 16, 0), (0, h * 16), (w * 16, h * 16)],
            [(2, h * 16)], [(2, 2)]])])
    for _ in range(count):
        w = 16 * rng.randint(1, 4)
        h = 16 * rng.randint(1, 4)

        def point():
            return rng.randint(0, w * 16), rng.randint(0, h * 16)

        paths = []
        for _ in range(rng.randint(1, 6)):
            rgba = bytes(rng.randrange(256) for _ in range(4))
            a = point()
            segments = [[point() for _ in range(rng.choice((1, 3)))]
                        for _ in range(rng.randint(1, 10))]
            segments[-1][-1] = a
            paths.append((rgba, a, segments))
        yield encode(w, h, paths)


def malformed():
    src = small_scene()
    yield b""
    yield src[:11]
    yield src[:23]
    yield src[:-1]
    yield src + b"!"
    for offset, replacement in (
        (0, b"X"), (4, b"\0\0"), (6, b"\x10\x04"), (4, b"\x11"),
        (10, b"\x01"), (18, b"\x01"), (20, b"\xff\xff"),
        (24, b"\x02"), (25, b"\xff\xff"), (40, b"\x03"),
    ):
        yield src[:offset] + replacement + src[offset + len(replacement):]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executables", nargs="+", type=Path)
    parser.add_argument("--count", type=int, default=150)
    args = parser.parse_args()
    binaries = [path.resolve() for path in args.executables]
    with tempfile.TemporaryDirectory() as tmp:
        for i, data in enumerate(scenes(Random(62157), args.count), 1):
            check(binaries, Path(tmp), f"scene {i}", data)
        for j, data in enumerate(malformed(), 1):
            check(binaries, Path(tmp), f"invalid scene {j}", data, valid=False)
    print(f"Verified {i} RGBA scenes and {j} malformed inputs.")
