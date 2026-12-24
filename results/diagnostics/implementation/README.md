# What changed in the executables

We rebuilt [the audited source](https://github.com/Shomvel/lang-speed-bench/tree/11668abf53987ab2d223abc7956137a72b7a1d14)
(A) and [the implementation update](https://github.com/Shomvel/lang-speed-bench/tree/e804ca580744f5047c2c85bd3e8960e2475133d2)
(B) in **one offline guest**. Both ran the same inputs, accounting helper
and native HTTP client. All five builds on each side passed their respective
checks (76 and 98 per build). We matched the 36 commands and selected 16
cases across all ten workloads for this diagnostic. The final HTTP load
was chosen separately. Do not combine these results with a scored run.

- [320 timings](samples.csv), in execution order. Each case and build ran
  ABBA or BAAB. No warmups or outlier removal. The two adjacent pairs
  reduce order effects; each version still has only **two** observations.
  A ran first in 40 of 80 blocks, B first in the other 40. This balance
  holds overall, not necessarily for each individual build.
- [160 hardware profiles](profiles.csv), one separate invocation per case,
  build and revision. Counters cover user mode. For HTTP, divide by that
  profile's `profile_requests`, which includes the drain. In the timing CSV,
  `requests` excludes the drain. Server CPU time includes startup and exit.
- [Source, build and CSV digests](collection.json). The source change
  includes the drivers as well as workload code. The C++ build adds
  `-fno-math-errno`. Changes here cannot isolate the effect of any one edit.

## Resources and instruction counts

The [implementation notes](../../../SPEC/alignment.md) describe the changes.
These are medians of the two timed observations, A → B. A minor fault need
not involve a disk read. Peak RSS is in MiB.

| Case | Build | Minor faults | Peak RSS |
|---|---|---:|---:|
| bfs/rmat20-1t | Zig Fast | 104,770.5 → 73,080 | 261.25 → 261.22 |
| bfs/rmat20-1t | Zig Safe | 123,442 → 75,902.5 | 325.83 → 263.99 |
| mini-sql/tpch | Zig Fast | 22,317 → 16,054.5 | 61.32 → 61.22 |
| mini-sql/tpch | Zig Safe | 25,837 → 16,116 | 75.21 → 61.66 |
| jq/entries/compact/1t | C++ | 5,214.5 → 3,193 | 15.20 → 15.14 |
| mini-uv/crates-10k | C++ | 12,568 → 6,441.5 | 39.87 → 25.98 |
| mini-uv/crates-10k | Zig Fast | 13,501.5 → 6,853.5 | 44.50 → 24.39 |
| mini-uv/crates-10k | Zig Safe | 14,919.5 → 7,446 | 52.85 → 26.76 |

In the independent profiles, retired machine instructions for the same
raster image fell by 33.4% in C++ and 12.1% in Rust. CoreMark under the
Wasm interpreter took 22.1–47.5% fewer machine instructions in all five
builds. These are host CPU counters. In a separate [interpreter trace](wasm-trace.md),
all five updated builds executed the same sequence of 14,922,339 Wasm
steps, including the same program counters and stack heights.

The B+ tree results show why lower instruction counts need not translate to
lower elapsed time. All five builds retired fewer instructions on both key
widths. Rust's typed pages use the standard slice `partition_point` operation
for binary search. On 16-byte keys the profile recorded 36.9% fewer
instructions and 84.8% fewer branch misses but **20.1% more cycles**.
Both adjacent timing pairs took about 30% longer. On Silesia, C++ took
21.9% longer in the timing sample, whereas its separate profile recorded
only 0.7% more cycles. The counters and wall times describe different
invocations; these observations alone don't establish a cause.
An [untimed structure check](btree-structure.md) found identical B+ tree
event streams across all five builds and both widths for 18 small inputs.

## All 80 blocks

Percent change in the median of B relative to A, **within the same build**.
For files a negative value means less elapsed time. For HTTP a positive
value means more requests per second. These are two-sample observations,
not scores. In 29 blocks one or both revisions varied by at least 10%
(high / low ≥ 1.10, †). In 19 blocks the direction of change reversed
between the two adjacent pairs (‡). Neither marker removes any data.

| Case | blood | cpp | rust | zig-fast | zig-safe |
|:---|---:|---:|---:|---:|---:|
| zlib/silesia | -5.2% | +21.9% | -12.2%†‡ | -9.6%† | -8.2% |
| zlib/synthetic | -0.3%†‡ | -5.3% | -13.3% | -18.3% | -28.0% |
| jq/access/select/1t | -25.5%†‡ | +21.5%† | -8.2%†‡ | -16.4%†‡ | -18.4%† |
| jq/entries/compact/1t | +21.1%†‡ | +25.5%†‡ | +7.2% | -51.7%† | -39.1% |
| jq/canada/compact/1t | +0.6%‡ | -19.5% | +14.8%† | -37.5% | -24.0% |
| bfs/rmat20-1t | +6.8%†‡ | -8.7% | +4.8% | -13.8% | -29.6% |
| bfs/rmat20-4t | -25.3%† | -10.0%†‡ | +38.9%†‡ | -3.9% | -38.9% |
| raster2d/tiger | +0.3% | -32.8% | -16.0% | +9.6% | +6.4% |
| cdcl-sat/3col60_5_9 | -2.7% | -0.1% | +3.4% | -2.3%‡ | -1.4%‡ |
| mini-wasm/coremark | -25.1% | -48.9% | -41.2%† | -18.0% | -27.7% |
| mini-sql/tpch | -5.7%† | -12.9% | +4.2%‡ | -14.8% | -19.1% |
| mini-uv/crates-10k | -7.5% | -0.7%†‡ | -12.6%† | -22.8% | -25.5% |
| http/json/1w | +9.2% | +6.1%† | +5.2%† | +2.4%‡ | +12.2% |
| http/json/4w | +12.4% | +15.4% | +4.0%†‡ | +6.2%†‡ | +12.7%† |
| btree/ycsb10m-u64 | -6.0%† | -11.8% | +2.7% | -10.9% | -15.3% |
| btree/ycsb10m-key16 | -3.4%†‡ | -5.9%† | +29.6% | -14.1%† | -28.4% |

## HTTP client sensitivity

Both A and B used four client threads and 64 connections. This experiment
used bursts of **16** for both throughput and a separate p99 measurement.
It retained 16,384 latency batches per HTTP timing. The [40 additional
throughput windows](pressure.csv) ran only B with four server workers,
alternating two and four client threads on the same four client CPUs.
Each pair used the same route, build and burst size. Each combination
ran in both orders.
Every window checked 1,024 extra drained requests and excluded them from
the measured rate. All 40 midpoint snapshots accounted for 64 connections.

| Route | Pairs | Median throughput ratio, 4/2 | Client cores 2 → 4 | Server cores 2 → 4 |
|---|---:|---:|---:|---:|
| Plaintext | 10 | 1.781 | 1.999 → 3.602 | 2.414 → 3.947 |
| JSON | 10 | 1.516 | 1.999 → 3.526 | 2.711 → 3.957 |

Throughput and server CPU use rose in all 20 adjacent pairs. With four
client threads, seven of the 20 windows still used at least 3.6 client
cores. See the separate [burst calibration](../http/) for why the scored
run uses bursts of **32** for throughput while keeping latency at 16.
