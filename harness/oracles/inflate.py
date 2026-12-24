"""Raw bytes and gzip checks independently generated using Python/zlib."""
import gzip
import struct
import zlib

from harness.datasets import CORPUS, SYNTHETIC


def fixtures():
    for name, raw, level, strategy in [
        ("empty", b"", 6, zlib.Z_DEFAULT_STRATEGY),
        ("stored", bytes(range(256)) * 10, 0, zlib.Z_DEFAULT_STRATEGY),
        ("fixed", b"abc" * 10000, 6, zlib.Z_FIXED),
        ("dynamic", b"A" * 300000 + b"tail", 6, zlib.Z_DEFAULT_STRATEGY),
    ]:
        enc = zlib.compressobj(level, zlib.DEFLATED, -15, 8, strategy)
        stream = enc.compress(raw) + enc.flush()
        blob = bytes.fromhex("1f8b0800000000000003") + stream + struct.pack("<II", zlib.crc32(raw), len(raw))
        yield name, blob, raw
    yield "wrong-crc", blob[:-8] + bytes([blob[-8] ^ 1]) + blob[-7:], None
    yield "truncated", blob[:-12] + blob[-8:], None
    yield "reserved-block", blob[:10] + b"\x07" + blob[-8:], None
    yield "short", blob[:9], None


def check(root, scratch, gate):
    for name, stream, expected in fixtures():
        path = scratch / name
        path.write_bytes(stream)
        gate("zlib", "inflate", [path], expected)
    for name in CORPUS + SYNTHETIC:
        path = root / "zlib" / (name + ".gz")
        raw = gzip.decompress(path.read_bytes())
        if raw != (root / "raw" / name).read_bytes():
            raise ValueError(f"reference disagrees with source: {name}")
        gate("zlib", "inflate", [path], raw)
    for group in (CORPUS, SYNTHETIC):
        gate("zlib", "inflate", [root / "zlib" / (s + ".gz") for s in group],
             b"".join((root / "raw" / s).read_bytes() for s in group))
    return [dict(name="zlib/" + group, mode="inflate", slug="zlib", cores=1,
                 paths=[root / "zlib" / (s + ".gz") for s in names])
            for group, names in [("silesia", CORPUS), ("synthetic", SYNTHETIC)]]
