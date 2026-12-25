"""Offline mini-wasm workload. Rebuild spec/coremark with rebuild.py and 100-module corpus with build_corpus.py."""
from hashlib import sha256
from pathlib import Path
import zlib

HERE = Path(__file__).resolve().parent
FILES = {
    "coremark.mw": "9b38ed692056be8f8d95d4c4e42c7068b28250be81572db667c57ff310dabe56",
    "coremark.expected": "a29385302be418fe92f9c170ba5d07eaad602cd3e0013ab04cf1c9ee5d7b3141",
    "spec.mw": "6e38c12b9b97abda302dcf686c7a4b0b584c9646c1dad2506f4a4c64743f2ad6",
    "spec.expected": "3eab6710a831136c9d5e5b7230ceda5948a870166793c9ba030b4ae444b211ca",
    "polybench-30.mw": "04cd4ab4d97e9adc6d5146f06803eef5b23142f5666eab77189164eaf74adf07",
    "polybench-30.expected": "4f8d99fc5e4c40520c579c3a4cf36eda123d632cf92c8b6e41baa8a4c83f2078",
    "algorithms-45.mw": "819568b007e379180464463d543b6b8fc3d4150c798a75e5dbf01318ba9e989e",
    "algorithms-45.expected": "9056d2baf5fccb8bebf783e0272800439ccccf61b7f19dfe8e0fe48cf74d1743",
    "systems-25.mw": "d99e46d7da216c28c9e00d4ab0896f183b2cd0e280349d4b643b8f51d4117f0c",
    "systems-25.expected": "66d32ee519d2d09e037a90891f30f3a2970b1d910d54870cd44e2c8c4d364f1e",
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
         "timed": key != "spec"}
        for key, mode in [
            ("spec", "spec"),
            ("coremark", "run"),
            ("polybench-30", "run"),
            ("algorithms-45", "run"),
            ("systems-25", "run"),
        ]
    ]


def oracle(root: Path, case: dict) -> bytes:
    name = case["file"].removesuffix(".mw") + ".expected"
    return _checked(name, (root / name).read_bytes())
