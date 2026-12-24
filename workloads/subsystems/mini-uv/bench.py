"""Frozen crates.io roots and external PubGrub answers; no network at runtime."""
import hashlib
import json
import lzma
from pathlib import Path

HERE = Path(__file__).resolve().parent
GRAPH_SHA = "864a65c1b76ae759da79bb5996fe11711f73dbb4827a755b6ccc9b20c2a96791"
ROOTS = """
polars-sql ignore-files foundation_api_common datafusion-expr candle-nn
reovim-core gts turnframe-core akar-function mago-syntax
anchor-lang aws-sdk-cloudwatch znippy-common typify-impl tokei
eframe biome_fs pi-async-rt concerto-app systemprompt-traits
tract-core wgpu wasmtime tokio-postgres criterion
bald-input-ppc64-opd reifydb-store-transaction graphql_client_codegen rlx-cpu shared-lint-arwaky
n0-future lambda_runtime irc hnsw_rs hdf5-metno
graphviz-rust fuel-ir fission-core dubbo-rs-common derive-deftly-macros
smolscale casbin inexor-rgf-core-model alloy-json-rpc wayle-core
git-ref revm-inspector scale-value vortex-functions inexor-rgf-model-command
""".split()


def checked(raw: bytes, expected: str) -> bytes:
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected:
        raise ValueError(f"mini-uv: expected {expected}, got {digest}")
    return raw


def workload():
    graph = checked(lzma.decompress((HERE / "snapshot.json.xz").read_bytes()), GRAPH_SHA)
    packages = dict(json.loads(graph))
    if len(packages) != 10_000 or len(set(ROOTS)) != 50 or len(ROOTS) != 50:
        raise ValueError("wrong snapshot dimensions")
    # A project is a real manifest from the graph, not a generated collection
    # of constraints. Sort explicitly so the project order is part of the ABI.
    projects = [[name, *packages[name][-1]] for name in sorted(ROOTS)]
    return b"[" + graph + b"," + json.dumps(projects, separators=(",", ":")).encode() + b"]"


INPUT_SHA = "dd9f37decb7d38e509d8250ec423c3e5d10744b1d289d8eeb30e085c894d09a4"
LOCK_SHA = "0a5aa194d8e3739ae08c686f6cb740caa9491fba56180baced3e1f1952a822fb"


def boundary():
    # Exercise both ends of the 62-release domain. Force a jump past an
    # unrelated decision on b when z conflicts with a's preferred version.
    versions = [
        "0.0.0", "0.0.3", "0.1.0", "0.1.4", "0.2.0", "1.0.0", "1.2.0",
        "1.2.3", "1.3.0", "2.0.0", *(f"3.0.{i}" for i in range(51)),
        "99999999.99999999.99999999",
    ]
    graph = [
        ["a", [["1.0.0", [["c", "^1"]]], ["2.0.0", [["c", "^2"]]]]],
        ["b", [["1.0.0", []], ["2.0.0", []]]],
        ["c", [[v, []] for v in versions]],
        ["z", [["1.0.0", [["c", "^1"]]]]],
    ]
    queries = [
        ["jump", "1.0.0", [["a", "*"], ["b", "*"], ["z", "*"]]],
        ["conflict", "1.0.0", [["a", "^2"], ["z", "*"]]],
        ["empty", "1.0.0", []],
    ]
    requirements = [
        "*", "0", "^0.0", "^0.0.0", "^0.0.2", "^0.1", "1", "~1", "~1.2",
        "=1.2", "=1.2.0", ">1.2,<2", ">=1.2.3,<=1.2", ">=2,<2", "<=3",
        ">3.0.49", "=99999999.99999999.99999999",
    ]
    queries.extend([f"q{i}", "1.0.0", [["c", req]]] for i, req in enumerate(requirements))
    return json.dumps([graph, queries], separators=(",", ":")).encode()


INVALID = b'[[["a",[["1.0.0",[]]]]],[["q","1.0.0",[["a","^01"]]]]]'

FILES = {
    "index.json": ("crates-10k", INPUT_SHA, "pubgrub.lock", LOCK_SHA),
    "boundary.json": (
        "boundary", "f9eddeb673630ece2633fd26e12beee906103b89e7c756a96235d724a0c12648",
        "boundary.lock", "b1816deb7c730643bb546405a7633fd1765b3f2c8d69f59bdcef56896cdd8315",
    ),
    "invalid.json": (
        "invalid", "3cc19d21d3a78337a302c98e4bc4d7c0f32f6eae662cc863794b139638bee672",
        None, None,
    ),
}


def prepare(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for name, data in (("index.json", workload()), ("boundary.json", boundary()), ("invalid.json", INVALID)):
        (root / name).write_bytes(checked(data, FILES[name][1]))


def cases(root: Path) -> list[dict]:
    result = []
    for name, (label, sha, lock, _) in FILES.items():
        checked((root / name).read_bytes(), sha)
        result.append({
            "name": f"mini-uv/{label}", "mode": "resolve", "file": name,
            "sha256": sha, "cores": 1, "timed": name == "index.json", "reject": lock is None,
            "hot": ["mini_uv", "index.Reader.dependencies", "solver.Solver.assign", "solver.Solver.add"],
        })
    return result


def oracle(root: Path, case: dict) -> bytes:
    _, sha, lock, lock_sha = FILES[case["file"]]
    if lock is None or case["mode"] != "resolve":
        raise ValueError("no reference for this case")
    checked((root / case["file"]).read_bytes(), sha)
    return checked((HERE / "oracle" / lock).read_bytes(), lock_sha)


if __name__ == "__main__":
    import sys
    data = boundary() if sys.argv[1:] == ["boundary"] else workload()
    sys.stdout.buffer.write(data)
