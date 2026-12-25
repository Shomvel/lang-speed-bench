"""Frozen crates.io & PyPI resolution workloads and external PubGrub answers; no network at runtime."""
import hashlib
import json
import lzma
from pathlib import Path

HERE = Path(__file__).resolve().parent
GRAPH_SHA = "864a65c1b76ae759da79bb5996fe11711f73dbb4827a755b6ccc9b20c2a96791"
PYPI_XZ_SHA = "7ede346cd67e4783b34abb30e7d45b34a54cfe2744ed62b88e03a24e8355d85b"
PYPI_BACKTRACK_XZ_SHA = "a72d6794d68a4b74120783259e0f1a452981b491a3960ee60856aab5cfb0dc36"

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
openvm-stark-sdk rolldown_resolver apollo-compiler gluonscan-core kona-genesis
mpris-server cw1155 surrealdb-common spl-token-interface x402-types
oxc_resolver grass_compiler crabwurcs-snfg wl-clipboard-rs tonic-prost-build
egg prost-build hanzo-ml serde_json_bytes cf-gears-toolkit-gts-macros
egui-winit snarkvm-algorithms typespace lance-arrow scirs2-optimize
oxigraph ntex-io biscuit-auth bat cursive_core
foyer-memory postgres jsonschema console-subscriber epaint
jwt-simple tower-sessions hayro yellowstone-grpc-client connectrpc-reflection
stylo_traits gix-config tui-logger freya-core nautilus-core
lopdf ec-gpu-gen gstreamer-pbutils near-sdk watchexec
""".split()


def checked(raw: bytes, expected: str) -> bytes:
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected:
        raise ValueError(f"mini-uv: expected {expected}, got {digest}")
    return raw


def crates_100() -> bytes:
    graph = checked(lzma.decompress((HERE / "snapshot.json.xz").read_bytes()), GRAPH_SHA)
    packages = dict(json.loads(graph))
    if len(packages) != 10_000 or len(set(ROOTS)) != 100 or len(ROOTS) != 100:
        raise ValueError("wrong snapshot dimensions")
    # A project is a real manifest from the graph, not a generated collection
    # of constraints. Sort explicitly so the project order is part of the ABI.
    projects = [[name, *packages[name][-1]] for name in sorted(ROOTS)]
    return b"[" + graph + b"," + json.dumps(projects, separators=(",", ":")).encode() + b"]"


def pypi_100() -> bytes:
    raw_xz = checked((HERE / "pypi-100.json.xz").read_bytes(), PYPI_XZ_SHA)
    return lzma.decompress(raw_xz)


def pypi_backtrack() -> bytes:
    raw_xz = checked((HERE / "pypi-backtrack.json.xz").read_bytes(), PYPI_BACKTRACK_XZ_SHA)
    return lzma.decompress(raw_xz)


def boundary() -> bytes:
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
    "crates-100.json": (
        "crates-100",
        "2b43edf2a4324fe4bb92fbd487a8c8f17b13abbc9b942f284bc623dc38480d0b",
        "crates-100.lock",
        "b99b14d7739e647826d9ddfbe7b79c95a7a2f3860dbc408052aaca7a80763ded",
        True,
    ),
    "pypi-100.json": (
        "pypi-100",
        "02313a76e6a55a96e6910ef2649d845683e2e043befb6047cdb29a80a9928d0a",
        "pypi-100.lock",
        "18a468fc17c4833332fba7df3224e5e3fda14afcbafdd3f7e7ad41a20216d33e",
        True,
    ),
    "pypi-backtrack.json": (
        "pypi-backtrack",
        "cdf9c9d578f49065675adbc9a1ba599e84cd0e1a86075d556bf3a0ce39f51eb6",
        "pypi-backtrack.lock",
        "1c146a56e7e733e1c204630bf843a69c3baa17daf497433707ec1cbb0fc27b1f",
        True,
    ),
    "boundary.json": (
        "boundary",
        "f9eddeb673630ece2633fd26e12beee906103b89e7c756a96235d724a0c12648",
        "boundary.lock",
        "b1816deb7c730643bb546405a7633fd1765b3f2c8d69f59bdcef56896cdd8315",
        False,
    ),
    "invalid.json": (
        "invalid",
        "3cc19d21d3a78337a302c98e4bc4d7c0f32f6eae662cc863794b139638bee672",
        None,
        None,
        False,
    ),
}

BUILDERS = {
    "crates-100.json": crates_100,
    "pypi-100.json": pypi_100,
    "pypi-backtrack.json": pypi_backtrack,
    "boundary.json": boundary,
    "invalid.json": lambda: INVALID,
}


def prepare(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for name, builder in BUILDERS.items():
        (root / name).write_bytes(checked(builder(), FILES[name][1]))


def cases(root: Path) -> list[dict]:
    result = []
    for name, (label, sha, lock, _, timed) in FILES.items():
        checked((root / name).read_bytes(), sha)
        result.append({
            "name": f"mini-uv/{label}", "mode": "resolve", "file": name,
            "sha256": sha, "cores": 1, "timed": timed, "reject": lock is None,
            "hot": ["mini_uv", "index.Reader.dependencies", "solver.Solver.assign", "solver.Solver.add"],
        })
    return result


def oracle(root: Path, case: dict) -> bytes:
    _, sha, lock, lock_sha, _ = FILES[case["file"]]
    if lock is None or case["mode"] != "resolve":
        raise ValueError("no reference for this case")
    checked((root / case["file"]).read_bytes(), sha)
    return checked((HERE / "oracle" / lock).read_bytes(), lock_sha)


if __name__ == "__main__":
    import sys
    which = sys.argv[1] if len(sys.argv) > 1 else "crates-100"
    key = which if which.endswith(".json") else which + ".json"
    sys.stdout.buffer.write(BUILDERS[key]())
