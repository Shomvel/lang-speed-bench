"""Check reported source and lock digests against a locally available Git commit."""
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_tree(revision):
    """Read files as data. Do not check out or import the historical revision."""
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("expected a full commit SHA")
    cmd = ["git", "archive", "--format=tar", revision, "env", "harness", "workloads"]
    data = subprocess.check_output(cmd, cwd=Path(__file__).resolve().parents[1])
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        return {item.name: archive.extractfile(item).read() for item in archive if item.isfile()}


def check(env, record=None):
    tree = source_tree(env["revision"])
    if record is not None:
        tree_id = subprocess.check_output(
            ["git", "rev-parse", env["revision"] + "^{tree}"],
            cwd=Path(__file__).resolve().parents[1], text=True).strip()
        if record["tree"] != tree_id:
            raise ValueError("collection tree differs from Git")
    selected = {entry["workload"] for entry in env["checks"]}
    roots = ("harness/", "env/") if "workloads" in env else ("harness/",)
    expected = {path: digest(blob) for path, blob in tree.items()
                if path.startswith(roots) or
                (path.startswith("workloads/") and path.split("/")[2] in selected)}
    reported = env["sources"]
    diffs = sorted(k for k in expected.keys() | reported.keys() if expected.get(k) != reported.get(k))
    if diffs:
        raise ValueError(f"source manifest differs from Git: {diffs}")
    lock = tree["env/tools.lock.json"]
    if env["tools"] != json.loads(lock) or env["tool_lock_sha256"] != digest(lock):
        raise ValueError("tool versions or digests differ from Git")
    if "runtimes" in env:
        runtime_lock = tree["env/runtimes.lock.json"]
        binaries = {k: sha for entry in json.loads(runtime_lock).values()
                    for k, sha in entry["binaries"].items()}
        if env["runtime_lock_sha256"] != digest(runtime_lock) or binaries != {
                k: v["sha256"] for k, v in env["runtimes"].items()}:
            raise ValueError("runtime binaries differ from Git lock")
    recipe = {k: digest(tree[k]) for k in (
        "env/Dockerfile", "env/install-tools.sh", "env/tools.lock.json",
        "harness/datasets.lock.json", "workloads/atomic/http/rust/Cargo.lock")}
    if env["image_recipe_sha256"] != digest(json.dumps(recipe, sort_keys=True).encode()):
        raise ValueError("base image recipe differs from Git")
    inputs = json.loads(tree["harness/datasets.lock.json"])["files"]
    for name, sha in inputs.items():
        if env["inputs"].get(name) != sha:
            raise ValueError(f"base input differs from Git lock: {name}")
    # Additional fixtures live in the individual specifications. Each
    # module pins the literal SHA-256 of the input (even generated traces).
    extra = set(env["inputs"]) - inputs.keys()
    wanted = {c["workload"] + "/" + file for c in env["checks"]
              if c["workload"] not in {"zlib", "jq", "http"} for file in c["files"]}
    if extra != wanted:
        raise ValueError("unexpected set of additional inputs")
    for name in extra:
        slug = name.split("/", 1)[0]
        path, = [p for p in tree if p.endswith("/" + slug + "/bench.py")]
        sha = env["inputs"][name]
        if not re.fullmatch(r"[0-9a-f]{64}", sha) or sha.encode() not in tree[path]:
            raise ValueError(f"input digest not declared by {path}: {name}")
    print(f"verified {len(expected)} sources, {len(env['inputs'])} input digests and tool lock "
          f"at {env['revision']}")
