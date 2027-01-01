# mini-sql — implementation references

The [execution contract](../../../SPEC/09-mini-sql.md#execution-contract)
includes decoding SQL1 columns, building indexes, parsing and binding the
supplied SQL, executing it in 1,024-row batches and emitting ordered rows.

## Upstream examples

The examples use DuckDB 1.4.3, DataFusion 51.0.0 and Velox v2026.10.02.00
to compare hot loops. They do not establish the origin of the benchmark code.

| Source | What to compare | Boundary |
|---|---|---|
| [DuckDB · `PhysicalFilter::ExecuteInternal`](https://github.com/duckdb/duckdb/blob/d1dc88f950d456d72493df452dabdcd13aa413dd/src/execution/operator/filter/physical_filter.cpp#L44-L55) | Evaluate a predicate into a selection vector; reference the input directly when every row survives. | mini-sql keeps row IDs per table and compacts a list of active lanes in place. It does not slice a DuckDB data chunk. |
| [DataFusion · `GroupedHashAggregateStream::group_aggregate_batch`](https://github.com/apache/datafusion/blob/fd35a09438a2b4841431f5e86ffef378cbbda7c9/datafusion/physical-plan/src/aggregates/row_hash.rs#L854-L947) | Intern group keys into row-aligned group indices, then pass the same indices to each accumulator. | mini-sql updates integer sums and counts in memory. It has no merge stage for spilled batches. |
| [Velox · `HashProbe::addInput`](https://github.com/facebookincubator/velox/blob/f7aaf9280f861c68620624b03cf23176acf6ba75/velox/exec/HashProbe.cpp#L810-L914) | Prepare lookups for active rows and skip the probe if no rows remain on the inner-join path. | mini-sql accepts only one- or two-key inner joins with unique build keys. It neither probes a Bloom filter nor handles outer joins. |

## In this repository

All four ports check that the full column is present before decoding it.
The column maximum lets each port validate dictionary IDs or build an index.
The second link in each row follows the data into a batch operator.

| Language | Source | Implementation choice |
|---|---|---|
| C++ | [`Catalog::load`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-sql/cpp/catalog.hpp#L129-L168) · [`sql_execute`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-sql/cpp/aggregate.hpp#L267-L284) | Copy little-endian cells into `make_unique_for_overwrite` storage, then read a const span. Skip remaining joins and expressions when a batch empties. |
| Rust | [`Catalog::load`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-sql/rust/catalog.rs#L132-L195) · [`Groups::sql_aggregate`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-sql/rust/aggregate.rs#L190-L202) | Collect `chunks_exact(4)` via `u32::from_le_bytes`. For each sum field, zip the batch values with the previously resolved group IDs. |
| Zig | [`Catalog.load`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-sql/zig/catalog.zig#L122-L160) · [`filterNumeric` / `sql_scan`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-sql/zig/vectors.zig#L25-L64) | Copy into an allocated slice on little-endian targets. Dispatch once per predicate to a `comptime` comparison over active lanes. |
| Blood | [`Catalog.load`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-sql/blood/catalog.blood#L143-L182) · [`sql_probe`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-sql/blood/vectors.blood#L142-L194) | Fill a mutable view of `Vec.filled` with little-endian loads while tracking the maximum. Choose the one- or two-key probe loop before iterating lanes. |

## Checks and evidence

[The fixture builder](bench.py) splits SF 0.25 into `scan-agg` (Q1, Q6),
`hash-join` (Q3, Q5) and `string-join` (Q9). Its SQLite oracle runs the
supplied statements independently and checks ordered output via the harness.
`operators` exercises a different schema outside timing.
[Additional checks](check.py) cover 144 generated queries and 17 invalid
inputs, including truncation inside a column.

[PR #15](https://github.com/Shomvel/lang-speed-bench/pull/15) reports
[paired column-decode experiments](../../../results/diagnostics/owned-buffers/README.md)
against the earlier code. The C++ change removed the initial vector zero fill
and changed the column owner. Median baseline time / candidate time was
1.041, 1.046 and 1.060 in the case order above. The
[Blood alternative](../../../results/diagnostics/owned-buffers/blood-sql.patch)
used reserved capacity and `push`; the corresponding ratios were 0.960,
0.951 and 0.953. Blood retained indexed writes.

These [samples](../../../results/diagnostics/owned-buffers/samples.csv)
measure whole commands within each language. They do not isolate a single
copy or update the five-build paired-v4 scores. The truncated-column check
was added after the timed comparisons.
