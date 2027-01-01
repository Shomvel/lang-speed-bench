# Owned buffers in BFS and mini-sql

The C++ changes remove staging in BFS and a zero fill in mini-sql.
Both reduced median command time on R-MAT and all three SQL inputs.
The Blood alternatives below did not show a consistent benefit and
remain diagnostic patches. These are **within-language comparisons**,
separate from the [paired-v4 scores](../../../README.md#results--paired-v4).

## Comparisons

A is [f6b3803](https://github.com/Shomvel/lang-speed-bench/tree/f6b38035eaccad16c71e55a88b5f27d99df919eb).
Each experiment compares A with **one** change (B) in a separate offline
guest. Each binary contains just the workload under test. Compare A and B
within a row only. The ratio is the median of same-round A time / B time;
above 1 favors B. Brackets give the middle half of the ratios, not a
confidence interval. The last column counts pairs in which B was faster.

| Experiment | Input / mode | A / B [P25, P75] | B faster |
|---|---|---:|---:|
| cpp-bfs | rmat20 decode | 1.073 [1.036, 1.093] | 16/16 |
| cpp-bfs | rmat20 1t | 1.075 [1.055, 1.092] | 15/16 |
| cpp-bfs | rmat20 4t | 1.051 [1.010, 1.100] | 13/16 |
| cpp-bfs | road-grid 1t | 1.017 [0.983, 1.061] | 10/16 |
| cpp-sql | scan-agg | 1.041 [1.033, 1.056] | 14/14 |
| cpp-sql | hash-join | 1.046 [1.041, 1.069] | 14/14 |
| cpp-sql | string-join | 1.060 [1.051, 1.083] | 13/14 |
| blood-bfs-decode | rmat20 decode | 0.996 [0.989, 0.999] | 3/12 |
| blood-bfs-decode | rmat20 1t | 0.993 [0.971, 1.003] | 4/12 |
| blood-bfs-decode | road-grid 1t | 1.001 [0.999, 1.025] | 9/12 |
| blood-sql | scan-agg | 0.960 [0.938, 0.983] | 6/32 |
| blood-sql | hash-join | 0.951 [0.934, 0.961] | 3/32 |
| blood-sql | string-join | 0.953 [0.946, 0.959] | 0/32 |
| blood-bfs-queues | rmat20 4t | 1.005 [0.964, 1.034] | 9/16 |
| blood-bfs-queues | rmat20 4tx8 | 0.953 [0.935, 1.010] | 5/16 |

## What changed

- **C++:** use [owned arrays for CSR](../../../workloads/atomic/bfs/cpp/main.cpp)
  instead of a 1,024-word staging array and repeated inserts. Copy each
  [SQL column](../../../workloads/subsystems/mini-sql/cpp/catalog.hpp)
  into a fixed-size allocation instead of resizing a vector before the copy.
  The measured SQL baseline calls `memset` then `memcpy` at this site;
  B calls `operator new[]` then `memcpy`. The column representation also
  changed, so the ratio describes the full edit.
- **Blood decode:** the [CSR](blood-bfs-decode.patch) and
  [SQL](blood-sql.patch) alternatives replace `Vec.filled` and indexed
  writes with `Vec.with_capacity` and `push`. Both retain the same
  little-endian loads and validation. On SQL, B lost 87 of 96 pairs.
- **Blood queues:** the [four-lane alternative](blood-bfs-queues.patch)
  allocates one discovery queue per lane per root. Each lane takes its
  queue from a private mutex before discovery. After the join, the caller
  merges the queues in lane order and swaps them back. Discovery holds
  no lock. Both versions use `run_workers` with lane zero on the caller.
  The comparison includes ownership transfer and synchronization costs;
  it does not isolate allocation cost. Both intervals cross 1.

## Reproduction and limits

Use the [release plugins](../../../harness/plugins/) and
[recorded fingerprints](fingerprints.json). For each C++ candidate,
take just the files listed under `changed_source_sha256` from
[86d6255](https://github.com/Shomvel/lang-speed-bench/tree/86d62552d4ed3f7d2e345674d0ced67e2a8b7294).
Apply each Blood patch separately to A with `git apply`.
Run the [BFS checks](../../../workloads/atomic/bfs/verify.py) or
[SQL checks](../../../workloads/subsystems/mini-sql/check.py) on both
binaries. The timed builds passed the FIFO or SQLite reference and the
published digests. Both SQL experiments used the original 144-query,
16-rejection check; the new truncated-column case is an additional
integration check.

Each case had two warmups per side, then an equal number of AB and BA
pairs. [All 540 measured commands](samples.csv) include process startup,
file I/O, decoding and teardown. `decode` skips traversal; `4tx8` reads
once and repeats the whole root list eight times. The
[launcher and probes](../../../harness/measure.py) used CPU 2 for serial
work and CPUs 0–3 for four lanes. To replay, group rows by experiment and
case, pair on round, and pass the two ordered series to
[`report.compare(B, A, "wall_s")`](../../../harness/report.py), restoring
`probe_cpus_ns` from the populated CPU columns. No comparison triggered
a paired-v4 stability flag. These short two-build runs do not establish
new five-build standings.
