"""Offline mini-wasm workload. Rebuild the small locked files with rebuild.py."""
from hashlib import sha256
from pathlib import Path
import zlib

HERE = Path(__file__).resolve().parent
FILES = {
    "coremark.mw": "9b38ed692056be8f8d95d4c4e42c7068b28250be81572db667c57ff310dabe56",
    "coremark.expected": "a29385302be418fe92f9c170ba5d07eaad602cd3e0013ab04cf1c9ee5d7b3141",
    "spec.mw": "6e38c12b9b97abda302dcf686c7a4b0b584c9646c1dad2506f4a4c64743f2ad6",
    "spec.expected": "3eab6710a831136c9d5e5b7230ceda5948a870166793c9ba030b4ae444b211ca",
}


def _checked(name, data):
    if sha256(data).hexdigest() != FILES[name]:
        raise ValueError(f"mini-wasm: unrecognized {name}")
    return data


def prepare(root: Path) -> None:
    for name in FILES:
        data = zlib.decompress((HERE / (name + ".z")).read_bytes())
        (root / name).write_bytes(_checked(name, data))


def cases(root: Path) -> list[dict]:
    return [
        {"name": f"mini-wasm/{key}", "mode": mode, "file": f"{key}.mw",
         "sha256": FILES[f"{key}.mw"], "cores": 1, "hot": ["wasm_execute", "wasm_numeric"],
         "timed": key == "coremark"}
        for key, mode in [("spec", "spec"), ("coremark", "run")]
    ]


def oracle(root: Path, case: dict) -> bytes:
    name = case["file"].removesuffix(".mw") + ".expected"
    return _checked(name, (root / name).read_bytes())
