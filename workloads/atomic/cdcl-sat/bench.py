"""Pinned SAT Competition graph-coloring inputs and independent witness checks."""
from collections import defaultdict
from hashlib import sha256
import lzma
from pathlib import Path
from urllib.request import urlopen

# Name, GBD identifier, exact DIMACS SHA-256, canonical model (hex) or None.
# The model only fixes which satisfying assignment to emit: check every clause below.
INSTANCES = {
    "3col120_5_2": ("037c423f56548082b1935e88c48ffdda",
                    "dc41014cb80b3615f0033085921b91cf5478d6cc070dd7f721fe5c8adcfa87be",
                    "5252d1f2e55a16d6bee41a04ef219d33541101211466f2dcd3c271aa093f"),
    "3col160_5_6": ("055836a43eb318de92f09c555ba4f3b5",
                    "6ab077d9ceb4d355a4c74d480fdafc611a1aa533382e69574bacf8730ff64ff3",
                    "3782334b3f14c0f215d8b6135f3efadfa7c7ba006f3dfccd0149faa9bad596eab064cec59429c267"),
    "3col60_5_9": ("010c9d7a6e9e6cac63f110915d9dd56e",
                   "fed80fa8c6f3aa1f7f830bbb36c0ac61ef12c82934196d55b8a22f2c79da07db", None),
}


def prepare(root: Path) -> None:
    for name, (key, digest, _) in INSTANCES.items():
        path = root / (name + ".cnf")
        if path.exists():
            data = path.read_bytes()
        else:
            with urlopen("https://benchmark-database.de/file/" + key, timeout=120) as response:
                data = lzma.decompress(response.read(), memlimit=128 << 20)
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"unexpected DIMACS input: {name}")
        if not path.exists():
            path.write_bytes(data)


def cases(root: Path) -> list[dict]:
    return [dict(name="cdcl-sat/" + name, mode="solve", file=name + ".cnf",
                 sha256=digest, cores=1, hot=["propagate", "analyze", "cdcl_sat", "cdcl-sat.main.Solver."],
                 timed=True)
            for name, (_, digest, _) in INSTANCES.items()]


def verify_rup(clauses, proof, variables):
    """Negate each proposed lemma, exhaust unit propagation and demand a conflict."""
    occurs = defaultdict(list)
    units = set()

    def add(c):
        if len(c) == 1:
            units.update(-v for v in c)
        for v in c:
            occurs[v].append(c)

    def conflict(lemma):
        false = units.union(lemma)
        if any(-v in false for v in false):
            return True
        todo = list(false)
        while todo:
            for clause in occurs[todo.pop()]:
                remaining = clause - false
                if not remaining:
                    return True
                if len(remaining) == 1:
                    forced = -next(iter(remaining))
                    if forced not in false:
                        false.add(forced)
                        todo.append(forced)
        return False

    for c in clauses:
        add(c)
    steps = proof.splitlines()
    if not steps or steps[-1] != b"0":
        raise ValueError("missing terminal empty clause")
    for row in steps:
        *literals, end = map(int, row.split())
        lemma = frozenset(literals)
        if end or not all(1 <= abs(v) <= variables for v in lemma) or not conflict(lemma):
            raise ValueError("invalid reverse unit propagation step")
        add(lemma)


def oracle(root: Path, case: dict) -> bytes:
    raw = (root / case["file"]).read_bytes()
    _, digest, model = INSTANCES[Path(case["file"]).stem]
    if sha256(raw).hexdigest() != digest:
        raise ValueError("CNF digest mismatch")
    header, *lines = raw.splitlines()
    variables, count = map(int, header.split()[2:])
    clauses = [frozenset(map(int, row.split()[:-1])) for row in lines]
    if len(clauses) != count or not all(r.endswith(b" 0") for r in lines):
        raise ValueError("invalid DIMACS fixture")
    if model is None:
        proof = Path(__file__).with_name("3col60_5_9.rup").read_bytes()
        verify_rup(clauses, proof, variables)
        return b"UNSAT\n"
    bits = format(int(model, 16), f"0{variables}b")
    true = {v if b == "1" else -v for v, b in enumerate(bits, 1)}
    if len(bits) != variables or any(c.isdisjoint(true) for c in clauses):
        raise ValueError("invalid reference model")
    return b"SAT\n" + bits.encode("ascii") + b"\n"
