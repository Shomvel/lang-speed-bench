#!/usr/bin/env python3
"""Materialize the public inputs at image build time. Verification never uses the network."""
import argparse
from hashlib import sha256, shake_256
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import urllib.request
import zipfile

LOCK = Path(__file__).with_name("datasets.lock.json")
DEFAULT = Path("/opt/langbench/data")
SILESIA = "https://raw.githubusercontent.com/MiloszKrajewski/SilesiaCorpus/3f3fa2cdbbb3795c903b74e774acb309e1360337/"
NATIVE = "https://raw.githubusercontent.com/miloyip/nativejson-benchmark/478d5727c2a4048e835a29c65adecc7d795360d5/data/"
CORPUS = "dickens mozilla mr nci ooffice osdb reymont samba sao webster x-ray xml".split()
DOCUMENTS = ["twitter.json", "citm_catalog.json", "canada.json"]
SYNTHETIC = ["source", "records", "entropy", "runs"]


def line(value, ascii_only=False):
    return (json.dumps(value, ensure_ascii=ascii_only, separators=(",", ":")) + "\n").encode()


def record(i):
    names = ("Renée", "林舟", 'A"B\\C', "Ada", "🌈", "𝄞\tá", "one\ntwo", "Μαρία")
    return {"user": {"id": i % 16381, "name": names[i % len(names)]},
            "path": f"/v{1 + i % 3}/items/{i * 97 % 9973}?n={i % 8}",
            "status": (200, 201, 403, 200, 304, 400, 503)[i % 7], "ms": i * 17 % 3001}


def streams():
    yield "access.ndjson", b"".join(line(record(i), i % 5 == 0) for i in range(150_000))
    mixed = bytearray()
    for i in range(20_000):
        row = record(151 * i)
        if i % 4 == 0:
            row = {"when": i, "tags": [True, None, {}, {"x": -i}], **row}
        elif i % 4 == 1:
            row = {"status": 500, "user": {"name": "a\u0000b", "id": i},
                   "path": None, "ms": -i, "bytes": [i, False, []]}
        elif i % 4 == 2:
            row = {"meta": {"item": i, "name": "🧩"}, "status": 404, "path": "/a\\b"}
        else:
            row = {"ms": 0, "user": {"id": i, "name": None}, "text": "\r\b\f\u001f\u007f"}
        mixed += line(row, i % 3 == 0)
    yield "mixed.ndjson", bytes(mixed)
    yield "entries.json", line([{"key": f"field-{i}", "value": [i, record(i)]}
                                for i in range(20_000)])


def synthetic():
    yield "source", b"".join(f"int f{i}(int x) {{ return x * {i % 719} + {i}; }}\n".encode()
                             for i in range(32768))
    yield "records", b"".join(line(record(i)) for i in range(16384))
    yield "entropy", shake_256(b"aligned-native-v1").digest(2 ** 20)
    yield "runs", (b"A" * 65536 + b"abc" * 21845 + b"\0") * 16


def check(name, data, digest):
    actual = sha256(data).hexdigest()
    if actual != digest:
        raise ValueError(f"{name}: expected {digest}, got {actual}")


def write_file(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    os.chmod(tmp.name, 0o644)
    os.replace(tmp.name, path)


def fetch(base, name, expected, cache):
    if cache and (cache / name).exists():
        data = (cache / name).read_bytes()
    else:
        with urllib.request.urlopen(base + name, timeout=180) as r:
            data = r.read()
    check(name, data, expected)
    return data


def materialize(root, archives, cache=None):
    hashes = {}

    def put(name, data):
        hashes[name] = sha256(data).hexdigest()
        write_file(root / name, data)

    def compress(name, raw):
        gz = subprocess.run(["gzip", "-n", "-6", "-c"], input=raw, capture_output=True,
                            check=True, env=dict(os.environ, GZIP="")).stdout
        put("zlib/" + name + ".gz", gz)
        put("raw/" + name, raw)

    for name in CORPUS:
        key = name + ".zip"
        blob = fetch(SILESIA, key, archives[key], cache)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            if z.namelist() != [name]:
                raise ValueError(f"unexpected archive layout: {name}")
            compress(name, z.read(name))
    for name in DOCUMENTS:
        put("jq/" + name, fetch(NATIVE, name, archives[name], cache))
    for name, raw in synthetic():
        compress(name, raw)
    for name, content in streams():
        put("jq/" + name, content)
    write_file(root / "SHA256SUMS", manifest(hashes))
    return hashes


def manifest(files):
    return "".join(f"{files[k]}  {k}\n" for k in sorted(files)).encode()


def verify(root=DEFAULT):
    files = json.loads(LOCK.read_text())["files"]
    if (root / "SHA256SUMS").read_bytes() != manifest(files):
        raise ValueError("SHA256SUMS differs from the published dataset lock")
    for name, expected in files.items():
        check(name, (root / name).read_bytes(), expected)
    return files


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "verify"])
    p.add_argument("--root", type=Path, default=DEFAULT)
    p.add_argument("--cache", type=Path, help="Local pinned .zip and NativeJSON files")
    args = p.parse_args()
    if args.action == "prepare":
        materialize(args.root, json.loads(LOCK.read_text())["archives"], args.cache)
    print(f"{len(verify(args.root))} inputs verified")
