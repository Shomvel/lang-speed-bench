"""Generate a projected TPC-H SF 0.1 database, then execute the same SQL in SQLite.

Only prepare() accesses the network. DBGen is a data generator, never a library
or part of a timed binary. Prices are cents and rates are whole percentages.
"""

import array
import hashlib
import io
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.request


REVISION = "32f1c1b92d1664dba542e927d23d86ffa57aa253"
URL = "https://codeload.github.com/electrum/tpch-dbgen/tar.gz/" + REVISION
ARCHIVE = "01d8a4fa0fff4be83a9f43dbdc5a69f560d34f5ff0b4dbff1fc3a5320baf6318"
TABLES = {
    "lineitem": "6fe51474be8c04e04737c83f1cea2feaf3179e4f3bd6ba08c5065928d96ee60b",
    "orders": "5e9fabe33d7f15596225a00da871f8c18b3da76f515c91119840c7115c50d101",
    "customer": "952d7f4ee8787657c94e488aae78524439f904fde9113382943ced58ba7895fa",
    "part": "f262984f0a5063d20b2aff651c5ac8ca1eea182b3ee75b6a5dab3854eb471997",
    "partsupp": "9a50586162af988723fa2c64969454ca34840e9a602bb9fbc974b9c3808f6620",
    "supplier": "75d5d11bd57607c5386295e74bb8edec4af5dd08d43c5831b67c224473be9a08",
    "nation": "66f96949939fa8fdf1c4ffed1e5f6c2842fe11a14b51fdc6ed1e17460031e8c5",
}

# DBGen column ordinals. The raw hashes protect against upstream/build drift.
SCHEMA = {
    "lineitem": [(0, "l_orderkey"), (1, "l_partkey"), (2, "l_suppkey"), (4, "l_quantity"),
                 (5, "l_extendedprice"), (6, "l_discount"), (7, "l_tax"), (8, "l_returnflag"),
                 (9, "l_linestatus"), (10, "l_shipdate")],
    "orders": [(0, "o_orderkey"), (1, "o_custkey"), (4, "o_orderdate"), (7, "o_shippriority")],
    "customer": [(0, "c_custkey"), (6, "c_mktsegment")],
    "part": [(0, "p_partkey"), (1, "p_name")],
    "partsupp": [(0, "ps_partkey"), (1, "ps_suppkey"), (3, "ps_supplycost")],
    "supplier": [(0, "s_suppkey"), (3, "s_nationkey")],
    "nation": [(0, "n_nationkey"), (1, "n_name")],
}
TEXT = {"l_returnflag", "l_linestatus", "c_mktsegment", "n_name", "p_name"}

# SQL is supplied in the input, not selected by any implementation.
QUERIES = [
    """SELECT l_returnflag, l_linestatus,
              SUM(l_quantity) AS sum_qty, SUM(l_extendedprice) AS sum_base_price,
              SUM(l_extendedprice * (100 - l_discount)) AS sum_disc_price,
              SUM(l_extendedprice * (100 - l_discount) * (100 + l_tax)) AS sum_charge,
              AVG(l_quantity) AS avg_qty, AVG(l_extendedprice) AS avg_price,
              AVG(l_discount) AS avg_disc, COUNT(*) AS count_order
       FROM lineitem
       WHERE l_shipdate <= 19980902
       GROUP BY l_returnflag, l_linestatus
       ORDER BY l_returnflag ASC, l_linestatus""",
    """SELECT l_orderkey, SUM(l_extendedprice * (100 - l_discount)) AS revenue,
              o_orderdate, o_shippriority
       FROM lineitem
       JOIN orders ON o_orderkey = l_orderkey
       JOIN customer ON c_custkey = o_custkey
       WHERE c_mktsegment = 'BUILDING' AND o_orderdate < 19950315 AND l_shipdate > 19950315
       GROUP BY l_orderkey, o_orderdate, o_shippriority
       ORDER BY revenue DESC, o_orderdate, l_orderkey LIMIT 10""",
    """SELECT SUM(l_extendedprice * l_discount) AS revenue
       FROM lineitem
       WHERE l_shipdate >= 19940101 AND l_shipdate < 19950101
         AND l_discount >= 5 AND l_discount <= 7 AND l_quantity < 24""",
    """SELECT n_name AS nation, o_orderdate / 10000 AS o_year,
              SUM(l_extendedprice * (100 - l_discount) - ps_supplycost * l_quantity * 100) AS sum_profit
       FROM lineitem
       JOIN part ON p_partkey = l_partkey
       JOIN supplier ON s_suppkey = l_suppkey
       JOIN partsupp ON ps_partkey = l_partkey AND ps_suppkey = l_suppkey
       JOIN orders ON o_orderkey = l_orderkey
       JOIN nation ON n_nationkey = s_nationkey
       WHERE p_name LIKE '%green%'
       GROUP BY nation, o_year
       ORDER BY nation, o_year DESC""",
]

# Different schema, grouping, join direction, key order, and predicates. No
# score from this input. Keep these SQL strings independent of the timed ones.
CHECK_QUERIES = [
    """select city, sum(price * (units + 2)) as total, count(*) as n, avg(price) as mean
       from sales join shop on shop_key = store
       where stamp > 4 and units >= 1 and city like '%o%'
       group by city order by total desc, city limit 2""",
    """SELECT sku, units * 10 AS batch, SUM(price - cost) AS margin
       FROM sales JOIN stock ON stock_store = store AND stock_sku = sku
       WHERE stamp <= 500 AND stamp >= 9 AND price > 8
       GROUP BY sku, batch ORDER BY margin DESC, batch, sku LIMIT 7""",
    "SELECT COUNT(*) AS n, AVG(price) AS mean, SUM(price) AS sales_total FROM sales WHERE stamp > 65535",
    "SELECT city, COUNT(*) AS n FROM shop WHERE city = 'unknown' GROUP BY city ORDER BY city",
    "SELECT store, COUNT(*) AS n FROM sales WHERE stamp = 12 GROUP BY store ORDER BY store DESC",
]


def u32(n):
    return struct.pack("<I", n)


def field(text):
    b = text.encode("ascii")
    return u32(len(b)) + b


def write_database(path, tables, queries):
    strings = sorted({value for _, columns in tables for _, kind, values in columns
                      if kind == 1 for value in values})
    codes = {value: i for i, value in enumerate(strings)}
    with path.open("wb") as out:
        out.write(b"SQL1" + u32(len(strings)))
        for text in strings:
            out.write(field(text))
        out.write(u32(len(tables)))
        for name, columns in tables:
            rows = len(columns[0][2])
            out.write(field(name) + u32(rows) + u32(len(columns)))
            for label, kind, data in columns:
                if len(data) != rows:
                    raise ValueError("inconsistent column lengths")
                out.write(field(label) + u32(kind))
                col = array.array("I", (codes[v] for v in data)) if kind == 1 else array.array("I", data)
                if sys.byteorder != "little":
                    col.byteswap()
                col.tofile(out)
        out.write(u32(len(queries)))
        for query in queries:
            out.write(field(query))


def file_hash(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def project(folder):
    tables = []
    for name, schema in SCHEMA.items():
        source = folder / (name + ".tbl")
        if file_hash(source) != TABLES[name]:
            raise ValueError(f"DBGen produced unexpected {name} rows")
        cols = [(key, 1 if key in TEXT else 2 if key == "l_shipdate" else 0,
                 [] if key in TEXT else array.array("I")) for _, key in schema]
        with source.open("rb") as f:
            for raw in f:
                row = raw.split(b"|")
                for (i, _), (_, kind, values) in zip(schema, cols):
                    s = row[i]
                    values.append(s.decode("ascii") if kind == 1 else
                                  int(s.replace(b"-", b"").replace(b".", b"")))
        tables.append((name, cols))
    return tables


def fixture(path):
    n = 4081
    tables = [
        ("sales", [
            ("sku", 0, [i % 7 for i in range(n)]),
            ("store", 0, [i % 5 for i in range(n)]),
            ("stamp", 2, [i * 537 % 997 for i in range(n)]),
            ("units", 0, [i % 3 for i in range(n)]),
            ("price", 0, [i * 11 % 31 for i in range(n)]),
        ]),
        ("shop", [
            ("shop_key", 0, list(range(5))),
            ("city", 1, ["Rome", "Tokyo", "Milan", "Boston", "London"]),
        ]),
        ("stock", [
            ("stock_store", 0, [i % 5 for i in range(35)]),
            ("stock_sku", 0, [i // 5 for i in range(35)]),
            ("cost", 0, [i + 10 for i in range(35)]),
        ]),
    ]
    write_database(path, tables, CHECK_QUERIES)


def generate(path):
    with tempfile.TemporaryDirectory(prefix="sql-dbgen-") as scratch:
        cache = os.environ.get("LANGBENCH_DBGEN_ARCHIVE")
        if cache:
            archive = Path(cache).read_bytes()
        else:
            with urllib.request.urlopen(URL, timeout=120) as res:
                archive = res.read()
        if hashlib.sha256(archive).hexdigest() != ARCHIVE:
            raise ValueError("unexpected DBGen archive")
        with tarfile.open(mode="r:gz", fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(path=scratch, filter="data")
        source = Path(scratch) / ("tpch-dbgen-" + REVISION)
        subprocess.run(["make", "-s", "MACHINE=LINUX", "CC=gcc -std=gnu89 -fcommon", "dbgen"],
                       cwd=source, check=True)
        # DBGen 2.14's tbl_open reads st_mode even if stat returns ENOENT.
        # Precreate regular files in this new scratch directory so neither an
        # interactive overwrite prompt nor the named-pipe branch is reachable.
        for table in (*TABLES, "region"):
            (source / (table + ".tbl")).touch(exist_ok=False)
        subprocess.run(["./dbgen", "-f", "-s", "0.1"], cwd=source, check=True,
                       env={"LC_ALL": "C"}, stdin=subprocess.DEVNULL, timeout=300)
        write_database(path, project(source), QUERIES)


LOCK = {
    "tpch": "facbad737a1e899765c39075f775fad93cfc8aade4da34674b0022dc7f5a248c",
    "operators": "e044123b2059cb2028e45b8b82e92f638bf00dd64b2e63fd0ea3d8cb996d4b15",
}


def prepare(root: Path):
    root.mkdir(exist_ok=True, parents=True)
    generate(root / "tpch.sql1")
    fixture(root / "operators.sql1")
    cases(root)


def cases(root: Path):
    result = []
    for name, expected in LOCK.items():
        filename = name + ".sql1"
        if file_hash(root / filename) != expected:
            raise ValueError(f"{filename}: database or query text changed")
        result.append({"name": "mini-sql/" + name, "file": filename, "mode": "query",
                       "sha256": expected, "cores": 1, "timed": name == "tpch",
                       "hot": ["sql_scan", "sql_execute", "sql_probe", "sql_evaluate", "sql_aggregate"]})
    return result


def render(value):
    if value is None:
        return "NULL"
    if isinstance(value, float):
        # AVG operands in this workload are nonnegative. One rounding rule for
        # all languages avoids depending on a printf implementation's ties.
        v = int(value * 10_000 + 0.5)
        return f"{v // 10_000}.{v % 10_000:04}"
    return str(value)


def oracle(root: Path, case: dict) -> bytes:
    path = root / case["file"]
    if file_hash(path) != case["sha256"]:
        raise ValueError("SQL input changed")
    with path.open("rb") as source, sqlite3.connect(":memory:") as db:
        def uint():
            return struct.unpack("<I", source.read(4))[0]

        def string():
            return source.read(uint()).decode("ascii")

        if source.read(4) != b"SQL1":
            raise ValueError("bad SQL1 header")
        dictionary = [string() for _ in range(uint())]
        for _ in range(uint()):
            name = string()
            rows, width = uint(), uint()
            cols, defs = [], []
            for _ in range(width):
                key, kind = string(), uint()
                column = array.array("I")
                column.fromfile(source, rows)
                if sys.byteorder != "little":
                    column.byteswap()
                cols.append([dictionary[i] for i in column] if kind == 1 else column)
                defs.append(key + (" TEXT" if kind == 1 else " INTEGER"))
            db.execute(f"CREATE TABLE {name} ({', '.join(defs)})")
            db.executemany(f"INSERT INTO {name} VALUES ({','.join('?' * width)})", zip(*cols))
        db.execute("PRAGMA case_sensitive_like=ON")
        results = []
        for _ in range(uint()):
            query = string()
            for row in db.execute(query):
                results.append("|".join(map(render, row)) + "\n")
            results.append("\n")
        if source.read(1):
            raise ValueError("trailing bytes in SQL1")
        return "".join(results).encode("ascii")
