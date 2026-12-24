"""Untimed jq and gzip differential checks for built suite binaries."""
import argparse
from collections import Counter
import os
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.datasets import line
from harness.oracles import inflate, queries


def json_inputs():
    rng = random.Random(4251)
    raw = bytearray(b" \r\n\t")
    for i in range(144):
        suffix = "中文🧬\x00\n\b\r\\\"\f\t\x7f"
        name = rng.randbytes(90).hex() + suffix
        path = "/" + rng.randbytes(100).hex() + suffix
        row = {"user": {"name": name, "id": i}, "status": [400, 399, 1000][i % 3],
               "path": path, "ms": [-i, None, {"n": True}]}
        if i % 11 == 0:
            row["user"]["name"] = None
        if i % 13 == 0:
            del row["user"]
        if i % 17 == 0:
            del row["status"]
        data = line(row, ascii_only=bool(i % 2))
        if i % 3:
            data = data.replace(b'"user":', b'"\\u0075ser":').replace(b'"name":', b'"nam\\u0065":')
        raw += b"\t" + data[:-1] + b" \r\n"
    for mode in ("name", "select", "compact"):
        yield "project", mode, bytes(raw) + b" \t"
    yield "tiny", "name", b"{}"
    yield "none", "select", b' \n{}\r\t{"status":399} \n'
    yield "utf8", "compact", line(["\x7f\x80\u07ff\u0800\ud7ff\ue000\uffff\U00010000\U0010ffff"])
    yield "arena", "entries", line([{"key": "\\🐍", "value": "中\x00" * 2500}], True) + b"[]\n"
    for count in (4096, 4097, 8193, 16385):
        dense = b"[" + b"1," * (count - 3) + b"0]"
        yield f"dense{count}", "compact", b"\t" + dense + b' \r\n"\\u00e9" [] \n' + dense + b"  "


def malformed_json():
    # A bad suffix must not leak the preceding result to stdout.
    prefix = b'{"status":400,"user":{"name":"ok"}}\n'
    for i, bad in enumerate((b'"\xc2', b'"\xe2\x82', b'"\xf0\x90\x80', b'"\x80"', b'"\xf0\x80\x80\x80"',
                             b'"\xed\xa0\x80"', b'"\xf4\x90\x80\x80"', b'"\\ud800\\u0061"',
                             b'"\xc2a"', b'"\\u00z0"', b'"\\', b'"raw\n"', b'-12.', b"{}[]", b"1e-")):
        yield f"bad{i}", "compact", prefix + bad
    for mode in ("name", "select"):
        yield "badprojection", mode, prefix + b'{"user":{"name":"\xe2\x82"}}'


def gzip_cases():
    yield from inflate.fixtures()
    rng = random.Random(137)
    for n in (1, 2, 3, 257, 32000):
        pattern = rng.randbytes(n)
        tail = (pattern * (65536 // n + 1))[:65536]
        for level, strategy, flush in ((0, 0, zlib.Z_SYNC_FLUSH), (6, zlib.Z_FIXED, zlib.Z_BLOCK),
                                       (6, 0, zlib.Z_SYNC_FLUSH), (9, 0, zlib.Z_BLOCK)):
            enc = zlib.compressobj(level, zlib.DEFLATED, -15, 8, strategy)
            stream = enc.compress(pattern) + enc.flush(flush)
            stream += enc.compress(tail) + enc.flush()
            blob = inflate.member(stream, pattern + tail)
            yield f"repeat-{n}-{level}-{strategy}", blob, pattern + tail
        for size in (len(pattern + tail) - 1, len(pattern + tail) + 1, 64 * 1024 * 1024 + 1):
            yield f"size-{n}-{size}", blob[:-4] + struct.pack("<I", size), None
        yield f"truncated-{n}", blob[:-9] + blob[-8:], None
        yield f"extra-{n}", blob[:-8] + b"\0" + blob[-8:], None
        yield f"crc-{n}", blob[:-8] + bytes([blob[-8] ^ 0x80]) + blob[-7:], None


def cases(tmp):
    for label, mode, data in json_inputs():
        path = tmp / (label + ".ndjson")
        path.write_bytes(data)
        expected = queries.oracle(mode, path)
        if mode in ("name", "select") and label == "project":
            if len(expected) <= len(data) // 8:
                raise ValueError(f"{mode} does not exercise output growth")
            parts = queries.split(path, tmp)
            if b"".join(queries.oracle(mode, p) for p in parts) != expected:
                raise ValueError(f"{mode} shard mismatch")
            for part in parts:
                yield "jq", mode, [part], queries.oracle(mode, part)
        yield "jq", mode, [path], expected
    for label, mode, data in malformed_json():
        path = tmp / (label + ".json")
        path.write_bytes(data)
        yield "jq", mode, [path], None
    batch, outputs = [], []
    for label, blob, raw in gzip_cases():
        d = zlib.decompressobj(31)
        try:
            ref = d.decompress(blob)
            if not d.eof or d.unused_data:
                ref = None
        except zlib.error:
            ref = None
        if raw != ref:
            raise ValueError(f"invalid gzip fixture {label}")
        path = tmp / (label + ".gz")
        path.write_bytes(blob)
        yield "zlib", "inflate", [path], raw
        if raw is not None and label.startswith("repeat-"):
            batch.append(path)
            outputs.append(raw)
    yield "zlib", "inflate", batch, b"".join(outputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", nargs="+", type=Path, metavar="BIN")
    args = parser.parse_args()
    binaries = [exe.resolve(strict=True) for exe in args.binaries]
    os.environ["LC_ALL"] = "C"
    checks = Counter()
    with tempfile.TemporaryDirectory(prefix="stream-edges-") as scratch:
        for slug, mode, paths, expected in cases(Path(scratch)):
            checks[slug + (" reject" if expected is None else " accept")] += 1
            for exe in binaries:
                job = subprocess.run([exe, slug, mode, *(p.name for p in paths)], cwd=scratch,
                                     capture_output=True, timeout=30)
                ok = job.returncode > 0 if expected is None else job.returncode == 0
                if not ok or job.stderr or job.stdout != (expected or b""):
                    raise SystemExit(f"{exe}: {slug} {mode} {paths}: exit {job.returncode}, "
                                     f"stdout {job.stdout[:120]!r}, stderr {job.stderr[:160]!r}")
    print(f"{len(binaries)} binaries: {dict(checks)} passed per binary")


if __name__ == "__main__":
    main()
