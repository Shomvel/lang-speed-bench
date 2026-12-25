# 09 · Column-store SQL engine

Run `EXE mini-sql query FILE.sql1`. One timed invocation loads the projected
database, builds its index, parses and binds **all four SQL statements**,
executes them in order, and emits every row. This is a single-core,
TPC-H-derived workload, not an audited TPC-H result. Database generation and
the independent SQLite run are outside the timing window. No engine may use
prebuilt indexes, precompiled plans, reference output or query-specific paths.

## Inputs and oracle

[bench.py](../workloads/subsystems/mini-sql/bench.py) pins
[DBGen 2.14](https://github.com/electrum/tpch-dbgen/tree/32f1c1b92d1664dba542e927d23d86ffa57aa253)
by commit and archive SHA-256. During preparation, Linux GCC and make build
the generator, then `dbgen -f -s 0.1` runs in a fresh temporary directory.
Set `LANGBENCH_DBGEN_ARCHIVE` to a local copy of the pinned tarball for
offline preparation. Check the raw SHA-256 of each projected table before
encoding. No DBGen source or raw dataset is included in the timed executable.

| Case | Scope | Input SHA-256 | Output SHA-256 |
| --- | --- | --- | --- |
| `tpch.sql1` | Timed, SF 0.1 | `facbad737a1e899765c39075f775fad93cfc8aade4da34674b0022dc7f5a248c` | `79d78b19c24a57f7995d6e112a28b1febcf6af6edd51998dc68f197e7abebeb4` |
| `operators.sql1` | Correctness only | `e044123b2059cb2028e45b8b82e92f638bf00dd64b2e63fd0ea3d8cb996d4b15` | `b63c81c0dd85bd02dfcc84afa3e519e0f4b71da3df98705b2448a19120caa3f1` |

The timed input contains 600,572 line items, 150,000 orders, 15,000 customers,
20,000 parts, 80,000 part/supplier pairs, 1,000 suppliers and 25 nations.
The projection retains 25 source columns. Dates use YYYYMMDD, money uses
cents, and rates use integer percentage points. Keep integer numerators:
discounted revenue and profit are in 1/100 cent units and the tax-inclusive
charge in 1/10,000 cent units. The SQL text in the generator defines the
precise expressions, projections and sort tie-breakers:

- Q1: return flag and status aggregates through 1998-09-02 (4 rows).
- Q3: BUILDING orders before 1995-03-15 with later shipments (top 10).
- Q6: 1994 shipments, 5–7% discount and quantity below 24 (1 row).
- Q9: profits by nation and order year for parts containing “green” (175 rows).

The independent oracle decodes the same file into SQLite `:memory:` tables,
enables case-sensitive LIKE, and executes the supplied SQL directly. Compare
the ordered ASCII output byte for byte, including a final LF after each row
and an additional LF per statement, even when no rows match. Fields use
`|` separators, no headers and no quoting. Print signed decimal integers
and raw text. For nonnegative AVG, use binary64 and print
`floor(mean * 10000 + 0.5)` scaled by 10,000 with exactly four fractional
digits. A scalar aggregate over zero rows yields COUNT 0 and NULL for SUM
and AVG; grouped queries over zero rows yield no rows. The timed output has
190 rows and 5,059 bytes. The independent sales/shop/stock fixture exercises
five different statements, including both empty-result rules.

## SQL1 format and supported SQL

The file starts with ASCII `SQL1`. Integers are unsigned 32-bit little-endian,
and a string is a byte count followed by that many ASCII bytes (at most 65,536).
There is no padding. The sections are:

1. Dictionary count (at most 100,000), then strictly increasing text strings.
2. Table count (1–8), then each table's name, row count (1–1,000,000),
   column count (1–32) and columns. Each column has a name, kind, and one
   integer per row: 0 = numeric, 1 = zero-based dictionary ID, 2 = indexed
   numeric with a maximum value span of 1,000,000. At most 64 columns total;
   table names and column names are each globally unique ignoring ASCII case.
3. Query count (1–64), then each SQL statement as a string. Reject trailing data.

A recursive-descent parser handles SELECT expressions, FROM, inner equijoins
on one or two keys, AND-connected WHERE comparisons, GROUP BY, ORDER BY
with ASC/DESC, LIMIT and an optional final semicolon. Identifiers and
keywords ignore ASCII case; text equality and `LIKE '%substring%'` are
case-sensitive. The substring contains no other wildcards. Numeric predicates
compare a column to an unsigned integer using `=`, `<`, `<=`, `>` or `>=`.
SELECT supports grouping keys, SUM, AVG and COUNT(*). Give each nontrivial
expression or aggregate a unique AS alias. Group and order keys reference
output labels; group exactly the nonaggregated fields. Averages are not sort
keys. Each multirow test supplies a total order.

Use precedence climbing for parentheses and left-associative integer
`+ - * /`, emitting postfix code. Truncate division toward zero. Limit
expressions to 16 recursive levels, 64 instructions and 16 stack entries;
allow at most 16 output fields. Bind names and types before execution.
Conservatively bound intermediate absolute values and sums using the column
maxima and base row count; reject potential signed 64-bit overflow, division
by zero on evaluated rows, bad bindings and nonunique build keys.

## Execution contract

- Reserve space for the declared dictionary after checking its size.
  Check that all of a column's bytes are present before decoding its
  contiguous 32-bit cells. Bulk-load an immutable B+ tree per
  indexed column by stable counting sort of row IDs. Pack leaves in runs
  of 64; append levels of up to 32 children per node, storing high fences.
  Intersect restrictions on the first applicable index into a half-open
  interval using lower-bound descents. Push residual filters to their scans.
- Reuse the same 1,024-row batch across queries. Each scan resets its
  active count, lane list and base row IDs before reading them. Allocate
  fresh join and group state for each query. Retain per-table row IDs and compact active
  lanes after each filter or join. Build one linear-probing hash table per
  joined relation in SQL order. Round twice the unfiltered build row count
  up to a power of two; store row IDs plus one, reserving zero for empty.
  Resolve collisions by comparing the full key. Each probe returns at most
  one row. Evaluate one postfix instruction over all selected lanes at a time.
- Hash grouped keys into 16 initial slots, doubling at 50% occupancy.
  Fold keys with `(h * 65599) XOR low32(x)` from zero; bucket a hash with
  `(z XOR (z >> 16)) AND mask` for `z = h * 2654435761` (32-bit wrapping).
  Use the same hash and probing policy for joins. Keep signed 64-bit sums
  and per-group counts. Retain at most LIMIT groups in a worst-first binary
  heap, breaking ties by group insertion order, then drain it in place.

For additional offline tests run
`python3 workloads/subsystems/mini-sql/check.py PATH_TO_BENCH [OTHER_BINARIES ...]`.
It checks 144 generated queries at leaf and vector boundaries and three
large-integer queries against SQLite, including distinct group keys with
the same low 32 bits. It requires clean rejection of 16 malformed inputs. Supply `--seed N` for
another deterministic dataset. These checks never contribute a timing sample.
