"""Prepare or verify additional inputs under /opt/langbench/data/<workload>."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys


WORKLOADS = Path(__file__).resolve().parents[1] / "workloads"
BASE = {"zlib", "jq", "http"}  # Prepared by harness/datasets.py in the base image.


def discover():
    found = {}
    for path in sorted(WORKLOADS.glob("*/*/bench.py")):
        slug = path.parent.name
        if slug in BASE:
            continue
        if slug in found:
            raise ValueError(f"duplicate workload: {slug}")
        found[slug] = path
    if not found:
        raise ValueError(f"no extra workloads under {WORKLOADS}")
    return found


def case_files(case):
    """Return ordered (filename, sha256) pairs for single- or multi-file cases."""
    if "files" in case:
        digests = case["sha256s"]
        if not case["files"] or set(case["files"]) != set(digests):
            raise ValueError(f"{case['name']}: files/sha256s mismatch")
        return [(f, digests[f]) for f in case["files"]]
    return [(case["file"], case["sha256"])]


def load(path, root, prepare=False):
    slug = path.parent.name
    spec = importlib.util.spec_from_file_location("data_" + slug.replace("-", "_"), path)
    workload = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(workload)
    if prepare:
        root.mkdir(parents=True, exist_ok=True)
        workload.prepare(root)
    cases = workload.cases(root)
    if not cases:
        raise ValueError(f"no cases for {slug}")

    # Multiple modes and thread counts can share a large input. Read it once,
    # but check every case's independent digest against the actual bytes.
    files = {}
    checked = {}
    for case in cases:
        name = case["name"]
        if not name.startswith(slug + "/") or name in checked:
            raise ValueError(f"invalid or duplicate case: {name}")
        pairs = case_files(case)
        for fname, expected_sha in pairs:
            file = root / fname
            if not file.resolve().is_relative_to(root.resolve()):
                raise ValueError(f"case file outside {root}: {file}")
            if file not in files:
                with file.open("rb") as stream:
                    files[file] = hashlib.file_digest(stream, "sha256").hexdigest()
            if files[file] != expected_sha:
                raise ValueError(f"{name}: unexpected input SHA-256 for {file}")
        checked[name] = case["sha256"]
        if (case["cores"] not in (1, 4) or case.get("reject") and case["timed"]
                or not case["hot"] or not case["mode"]):
            raise ValueError(f"{name}: invalid workload parameters")
    if not any(c["timed"] for c in cases):
        raise ValueError(f"no timed case for {slug}")
    return workload, cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "verify"))
    parser.add_argument("--root", type=Path, default=Path("/opt/langbench/data"))
    parser.add_argument("--only", nargs="+", metavar="SLUG", help="select one or more workloads")
    args = parser.parse_args()
    paths = discover()
    selected = set(args.only or paths)
    unknown = selected - paths.keys()
    if unknown:
        parser.error("unknown workloads: " + ", ".join(sorted(unknown)))
    # Keep verify read-only, including when invoked from a writable checkout.
    sys.dont_write_bytecode = True
    results = {}
    for slug in sorted(selected):
        print(f"{args.command}: {slug}", file=sys.stderr, flush=True)
        _, cases = load(paths[slug], args.root / slug, args.command == "prepare")
        results.update({c["name"]: c["sha256"] for c in cases})
    print(json.dumps(results, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
