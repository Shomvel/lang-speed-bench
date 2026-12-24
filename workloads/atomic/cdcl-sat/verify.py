"""Differential checks for built drivers; no network, no benchmark timing."""
import argparse
import itertools
from pathlib import Path
import random
import subprocess
import tempfile


def check(binaries, root, data, valid=True):
    (root / "small.cnf").write_bytes(data)
    witness = None
    for binary in binaries:
        command = [binary, "cdcl-sat", "solve", "small.cnf"]
        p = subprocess.run(command, cwd=root, capture_output=True, timeout=10)
        if p.stderr or (p.returncode != 0 if valid else p.returncode <= 0 or p.stdout):
            raise ValueError(f"{binary}: exit {p.returncode}, {p.stderr[:200]!r} on {data!r}")
        if witness is not None and p.stdout != witness:
            raise ValueError(f"{binary}: different witness on {data!r}")
        witness = p.stdout
    return witness


def verify(binaries, root, count):
    rng = random.Random(42110)
    for i in range(count):
        n = rng.randint(1, 10)
        clauses = []
        for _ in range(rng.randint(0, 7 * n)):
            width = rng.randint(1 if i % 5 == 0 else min(2, n), min(n, 4))
            clauses.append([v * rng.choice([-1, 1]) for v in rng.sample(range(1, n + 1), width)])
        if i % 17 == 0:
            clauses.append([])
        header = f"c case {i}\np cnf {n} {len(clauses)}\n"
        rows = "".join(" ".join(map(str, c + [0])) + "\n" for c in clauses)
        answer = check(binaries, root, (header + rows).encode())

        def satisfies(bits):
            return all(any((bits[abs(v) - 1] == "1") == (v > 0) for v in c) for c in clauses)

        if answer == b"UNSAT\n":
            if any(satisfies(t) for t in itertools.product("01", repeat=n)):
                raise ValueError(f"spurious UNSAT on case {i}")
        else:
            bits = answer[4:-1].decode()
            if (not answer.startswith(b"SAT\n") or not answer.endswith(b"\n")
                    or len(bits) != n or set(bits) - set("01") or not satisfies(bits)):
                raise ValueError(f"bad assignment on case {i}")

    for bad in (b"", b"c", b"p cnf 2", b"p cnf 3 1\n1 2", b"p cnf 3 1\n3 4 0",
                b"p cnf 3 1\n1 1 0", b"p cnf 3 1\n1 -1 0", b"p cnf 1 1\n-0",
                b"p cnf 1 1\n1x 0", b"p cnf 2 0\n1 0", b"p cnf 1 0\x0c",
                b"\x0bp cnf 1 0", b"p cnf 1 1\n1\x0c0"):
        check(binaries, root, bad, valid=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executables", nargs="+", type=Path)
    parser.add_argument("--count", type=int, default=500)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as scratch:
        verify([p.resolve() for p in args.executables], Path(scratch), args.count)
    print(f"Verified {args.count} formulas and 13 malformed inputs.")
