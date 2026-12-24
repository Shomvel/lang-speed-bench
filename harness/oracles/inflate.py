"""Raw bytes and gzip checks independently generated using Python/zlib."""
import gzip
import struct
import zlib

from harness.datasets import CORPUS, SYNTHETIC


def member(stream, raw):
    return (bytes.fromhex("1f8b0800000000000003") + stream
            + struct.pack("<II", zlib.crc32(raw), len(raw)))


def fixtures():
    for name, raw, level, strategy in [
        ("empty", b"", 6, zlib.Z_DEFAULT_STRATEGY),
        ("stored", bytes(range(256)) * 10, 0, zlib.Z_DEFAULT_STRATEGY),
        ("fixed", b"abc" * 10000, 6, zlib.Z_FIXED),
        ("dynamic", b"A" * 300000 + b"tail", 6, zlib.Z_DEFAULT_STRATEGY),
    ]:
        enc = zlib.compressobj(level, zlib.DEFLATED, -15, 8, strategy)
        stream = enc.compress(raw) + enc.flush()
        blob = member(stream, raw)
        yield name, blob, raw
    yield "wrong-crc", blob[:-8] + bytes([blob[-8] ^ 1]) + blob[-7:], None
    yield "truncated", blob[:-12] + blob[-8:], None
    yield "reserved-block", blob[:10] + b"\x07" + blob[-8:], None
    yield "short", blob[:9], None

    # Hand-packed RFC 1951 streams. The second fixed block starts off the
    # byte boundary and copies from the first block, with distance one.
    # The third block switches to byte-aligned stored data.
    yield "cross-block", member(bytes.fromhex("7204080800010300fcff424344"), b"AAAABCD"), b"AAAABCD"
    yield "max-overlap", member(bytes.fromhex("731c0500"), b"A" * 259), b"A" * 259
    # Dynamic lengths for A, end-of-block and length 3 are 1, 2, 2.
    # The last byte selects an empty or singleton distance tree and a
    # literal-only stream or match. Both unused table slots must fail.
    prefix = bytes.fromhex("0dc0010900000080a06dfe3f55")
    yield "unused-distance", member(prefix + b"\x08", b"A"), b"A"
    yield "singleton-distance", member(prefix + b"\x5a", b"AAAA"), b"AAAA"
    yield "empty-distance-match", member(prefix + b"\x58", b"AAAA"), None
    yield "singleton-hole", member(prefix + b"\x7a", b"AAAA"), None

    # Match the trailer to the result a decoder might produce if it
    # incorrectly accepted virtual zero bits or copied beyond its bounds.
    for name, encoded, raw in [
        ("short-eob", "03", b""),
        ("short-stored", "010300fcff4142", b"AB\x00"),
        ("short-distance-extra", "73045e", b"AAAA"),
        ("short-dynamic-header", "0dc00109", b""),
        ("reserved-length", "1b0300", b""),
        ("reserved-distance", "73043e00", b"AAAA"),
        ("missing-history", "030200", b"\x00" * 3),
        ("match-past-end", "73040200", b"AAA"),
        ("literal-past-end", "730400", b""),
        ("extra-byte", "030000", b""),
    ]:
        yield name, member(bytes.fromhex(encoded), raw), None


def check(root, scratch, gate):
    for name, stream, expected in fixtures():
        # Require one complete member: gzip.decompress allows trailing zeroes.
        decoder = zlib.decompressobj(31)
        try:
            reference = decoder.decompress(stream)
            if not decoder.eof or decoder.unused_data:
                reference = None
        except zlib.error:
            reference = None
        if reference != expected:
            raise ValueError(f"invalid gzip fixture: {name}")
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
