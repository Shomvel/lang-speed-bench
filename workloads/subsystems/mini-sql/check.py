"""Offline differential and rejection checks for already-built suite binaries."""

import argparse
from pathlib import Path
import random
import subprocess
import tempfile

import bench


def database(n, rng):
    # Repeated high keys span leaves; deliberately omit some dimension rows.
    centers = ["York", "Kyoto", "Pomona", "Lyon", "Boston", "oxford", "Oxford"]
    return [
        ("sales", [
            ("unit", 0, [rng.randrange(17) for _ in range(n)]),
            ("store", 0, [rng.randrange(9) for _ in range(n)]),
            ("stamp", 2, [2**32 - 1 - rng.randrange(12) for _ in range(n)]),
            ("qty", 2, [rng.randrange(31) for _ in range(n)]),
            ("price", 0, [rng.randrange(10000) for _ in range(n)]),
        ]),
        ("places", [
            ("place", 0, list(range(7))),
            ("city", 1, centers),
        ]),
        ("costs", [
            ("depot", 0, [i % 7 for i in range(112)]),
            ("sku", 0, [i // 7 for i in range(112)]),
            ("cost", 0, [rng.randrange(10000) for _ in range(112)]),
        ]),
        ("taxes", [
            ("location", 1, centers[::-1]),
            ("rate", 0, list(range(7))),
        ]),
    ]


def queries(rng):
    yield "SELECT COUNT(*) AS n FROM sales WHERE stamp <= 4294967295"
    yield "SELECT SUM(price) AS total FROM sales WHERE stamp > 4294967295"
    yield "SELECT COUNT(*) AS n FROM sales WHERE stamp = 4294967295"
    yield "SELECT COUNT(*) AS n FROM sales WHERE stamp > 4294967291 AND stamp < 4294967287"
    yield "SELECT AVG(qty) AS mean FROM sales WHERE qty >= 31"
    yield "SELECT unit - 9 AS d, SUM((price - 1000) / 3) AS delta FROM sales GROUP BY d ORDER BY d"
    yield "SELECT city FROM places GROUP BY city ORDER BY city LIMIT 0"
    yield "SELECT city FROM places WHERE city LIKE '%ox%' GROUP BY city ORDER BY city DESC"
    yield "SELECT city FROM places WHERE city = 'Oxford' GROUP BY city ORDER BY city"
    yield """SELECT place, COUNT(*) AS n, SUM(rate * qty) AS tax
             FROM SALES JOIN places ON STORE = place JOIN taxes ON city = location
             GROUP BY place ORDER BY n DESC, place;"""
    for _ in range(6):
        lo = 2**32 - 1 - rng.randrange(12)
        minimum = rng.randrange(20)
        maximum = rng.randrange(minimum, 31)
        limit = rng.randrange(1, 24)
        yield f"""select unit, city, sum((price - cost) * qty) as margin,
                         count(*) as n, avg(price) as mean
                  from sales join places on place = store
                  join costs on unit = sku and depot = place
                  where stamp >= {lo} and qty <= {maximum} and qty > {minimum}
                        and city like '%o%'
                  group by unit, city order by margin desc, unit, city limit {limit}"""


def precision_cases():
    # A single row permits the largest signed sum under the conservative bound.
    yield "signed limit", [("amounts", [("u", 0, [4294967295])])], [
        """SELECT SUM(u * 2147483648 + 2147483647) AS total,
                  SUM((0 - (u * 2147483648 + 2147483647)) / 3) AS quotient
           FROM amounts""",
    ]
    # Distinct group keys share all low 32 bits; both keys and the total exceed 2**53.
    yield "wide keys", [("sales", [
        ("gid", 0, [2097152, 2097153, 2097152]),
        ("stamp", 2, [4294967295, 4294967294, 4294967293]),
    ])], [
        """SELECT gid * (4294967295 + 1) + 7 AS k, COUNT(*) AS n
           FROM sales WHERE stamp <= 4294967295 GROUP BY k ORDER BY k""",
        "SELECT SUM(stamp * 2097153) AS total FROM sales",
    ]


def invalid(path, tables):
    count = "SELECT COUNT(*) AS n FROM sales"
    bench.write_database(path, tables, [count])
    valid = path.read_bytes()
    yield "truncated", valid[:-1]
    yield "trailing", valid + b"\0"
    yield "dictionary order", valid.replace(b"Boston", b"Zurich", 1)
    yield "duplicate text", valid.replace(b"Oxford", b"Pomona", 1)
    yield "duplicate column", valid.replace(bench.field("place"), bench.field("STORE"), 1)
    yield "duplicate table", valid.replace(b"costs", b"SALES", 1)
    for sql in (
        "SELECT COUNT(*) AS n, SUM(price) AS N FROM sales",
        "SELECT SUM(city) AS total FROM places",
        "SELECT SUM(price) AS total FROM places",
        "SELECT SUM(qty / (unit - unit)) AS total FROM sales",
        "SELECT SUM(4294967295 * stamp) AS total FROM sales",
        "SELECT COUNT(*) AS n FROM sales JOIN costs ON store = depot",
        "SELECT COUNT(*) AS n FROM places WHERE city LIKE '%Y_%'",
        "SELECT COUNT(*) AS n FROM sales WHERE stamp > 4294967296",
        "SELECT unit, COUNT(*) AS n FROM sales GROUP BY n",
        "SELECT COUNT(*) AS n FROM sales WHERE unit = 'broken",
    ):
        bench.write_database(path, tables, [sql])
        yield sql, path.read_bytes()


def check(binaries, path, label, expected):
    for exe in binaries:
        p = subprocess.run([exe, "mini-sql", "query", path.name], cwd=path.parent,
                           capture_output=True, timeout=30)
        if expected is None:
            ok = 0 < p.returncode < 64 and not p.stdout
        else:
            ok = p.returncode == 0 and p.stdout == expected
        if not ok or p.stderr:
            raise SystemExit(f"{exe} failed {label}: status {p.returncode}, "
                             f"stderr {p.stderr[:180]!r}, output {p.stdout[:180]!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", nargs="+", type=Path)
    parser.add_argument("--seed", type=int, default=9403)
    args = parser.parse_args()
    binaries = [exe.resolve(strict=True) for exe in args.binaries]
    rng = random.Random(args.seed)
    with tempfile.TemporaryDirectory(prefix="sql-check-") as scratch:
        path = Path(scratch) / "input.sql1"
        total = rejects = 0
        for n in (1, 63, 64, 65, 1023, 1024, 1025, 2049, 8193):
            statements = list(queries(rng))
            bench.write_database(path, database(n, rng), statements)
            case = {"file": path.name, "sha256": bench.file_hash(path)}
            check(binaries, path, f"n={n}", bench.oracle(path.parent, case))
            total += len(statements)
        for label, tables, statements in precision_cases():
            bench.write_database(path, tables, statements)
            case = {"file": path.name, "sha256": bench.file_hash(path)}
            check(binaries, path, label, bench.oracle(path.parent, case))
            total += len(statements)
        for name, data in invalid(path, database(97, rng)):
            path.write_bytes(data)
            check(binaries, path, name, None)
            rejects += 1
    print(f"{len(binaries)} binaries: {total} queries match SQLite, "
          f"{rejects} invalid inputs rejected per binary (seed {args.seed})")


if __name__ == "__main__":
    main()
