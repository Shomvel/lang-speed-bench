"""Recreate the compact snapshot from a crates.io index archive (not timed).

Only metadata is read; code from the indexed crates is never fetched or run.
Pass the archive on disk to avoid downloading it again.
"""
import argparse
from collections import Counter
import json
import lzma
from pathlib import Path
import re
import tarfile
import tempfile

from bench import GRAPH_SHA, checked

HERE = Path(__file__).resolve().parent
REV = "932b633f7ab29a4109a632f406d94c15d8169e57"
URL = f"https://codeload.github.com/rust-lang/crates.io-index/tar.gz/{REV}"
NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
NUMBER = r"(?:0|[1-9][0-9]{0,7})"
VERSION = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}")
PART = re.compile(rf"(?:[<>=~^]|[<>]=)?{NUMBER}(?:\.{NUMBER}){{0,2}}")
LIMIT = 10_000


def dump(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def stable_requirements(name, deps):
    """Exclude a release with dependencies outside the selected grammar."""
    found = {}
    for d in deps:
        if d["optional"] or d.get("target") or d["kind"] not in (None, "normal"):
            continue
        target = d.get("package") or d["name"]
        req = d["req"].replace(" ", "")
        if target == name or target in found or not NAME.fullmatch(target):
            return None
        if req != "*" and not all(PART.fullmatch(k) for k in req.split(",")):
            return None
        found[target] = req
    return sorted(found.items())


def sample(lines):
    candidates = []
    name = None
    for row in lines:
        item = json.loads(row)
        name = item["name"]
        if item["yanked"] or not VERSION.fullmatch(item["vers"]):
            continue
        deps = stable_requirements(item["name"], item["deps"])
        if deps is not None:
            version = tuple(map(int, item["vers"].split(".")))
            candidates.append((version, item["vers"], deps))
    # Retain the newest stable patch of each of the twelve latest minor lines.
    minor = {}
    for v, text, deps in sorted(candidates):
        minor[v[:2]] = [text, deps]
    return name, list(minor.values())[-12:]


def collect(archive, spool):
    rank = Counter()
    offsets = {}
    with tarfile.open(archive, mode="r|gz", bufsize=2**20) as src:
        for entry in src:
            if not entry.isfile():
                continue
            prefix, *_, name = entry.name.split("/")
            if prefix != f"crates.io-index-{REV}":
                raise ValueError("wrong crates.io revision")
            if not NAME.fullmatch(name):
                continue
            name, versions = sample(src.extractfile(entry))
            if not versions:
                continue
            offsets[name] = spool.tell()
            spool.write(dump(versions) + b"\n")
            rank.update(n for n, _ in versions[-1][1])
    return offsets, sorted(offsets, key=lambda name: (-rank[name], name))


def project(spool, offsets, ranked):
    """Take dependency-closed components of the highest referenced crates."""
    packages = {}
    for root in ranked:
        if root in packages:
            continue
        component = {}
        stack = [root]
        while stack:
            name = stack.pop()
            if name in packages or name in component:
                continue
            if name not in offsets or len(component) == LIMIT - len(packages):
                break
            spool.seek(offsets[name])
            component[name] = json.loads(spool.readline())
            stack.extend(n for _, deps in component[name] for n, _ in deps)
        else:
            packages.update(component)
            if len(packages) == LIMIT:
                return sorted(packages.items())
    raise ValueError("not enough complete packages")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help=URL)
    parser.add_argument("--output", type=Path, default=HERE / "snapshot.json.xz")
    args = parser.parse_args()
    with tempfile.TemporaryFile() as spool:
        offsets, ranked = collect(args.archive, spool)
        graph = project(spool, offsets, ranked)
    content = checked(dump(graph), GRAPH_SHA)
    print(len(graph), "packages;", sum(len(v) for _, v in graph), "releases; SHA256:",
          GRAPH_SHA)
    args.output.write_bytes(lzma.compress(content, preset=6))


if __name__ == "__main__":
    main()
