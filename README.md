# lang-speed-bench

**Aligned Native** compares four languages across ten workloads on Linux
x86-64-v3. The algorithm, inputs, operations and required output are fixed.
Each language can use its own types, standard containers and control flow.
C++ is the reference. Rust and Blood each have one release configuration;
Zig runs the same source with safety checks both on and off.

[Paired v3 report](results/20261225-linux-x86_64-v3-paired-v3/report.md) · [Raw data](results/20261225-linux-x86_64-v3-paired-v3/) · [Reproduce](#reproduce) ·
[Rules](SPEC/rules.md) · [Fairness](SPEC/fairness.md) ·
[Implementation & reference patterns](SPEC/alignment.md) · [All runs](results/README.md)

## Results · paired v3

One offline guest built [the measured revision](https://github.com/Shomvel/lang-speed-bench/tree/181ae57ffd28b140e657cf4c78ae23d1ff7480e7).
Every build passed **98 independent checks**, including 26 expected
rejections. For each of 36 cases the harness discarded two warmups per
build, then collected 25 rounds with balanced execution order. All
**4,500 samples**, **8,250 worker-CPU probes**, **12,288,000 latency
batches** and **375 warmed BFS diagnostic invocations** are retained.
Paired v3 enables `--lto thin` on Blood (matching C++ `-flto=thin`,
Rust `lto=thin`, and Zig single-unit release builds) and applies symmetric
idiomatic patterns across all ten workloads (documented in
[SPEC/alignment.md](SPEC/alignment.md#idiomatic-reference-patterns-paired-v3)).
For earlier revisions, see the
[historical v2 report](results/20261224-linux-x86_64-v3-paired-v2/report.md)
and [historical v1 report](results/20261224-linux-x86_64-v3-paired-v1/report.md).

Read each cell as **median ± median absolute deviation (MAD)**. A ratio
above 1 favors the candidate. We take the median of same-round ratios:
C++ time / candidate time for file commands, candidate rate / C++ rate
for HTTP. The ratio can differ from
dividing the displayed medians. HTTP p99 is the median of 25 separately
measured batch p99s (16 requests for plaintext and JSON, one for health).

The [paired-v3 rules](SPEC/rules.md#paired-comparisons-paired-v3--paired-v2)
scored **97 of 144** comparisons against C++ across **all 10 workloads**
(withholding 47: 27 `startup`, 20 `tail`, 4 `split`, 2 `drift`, 1 `spread`,
and **0 `probe`**; flags can overlap; 11 reference cells also show flags).
A flag replaces the ratio but leaves the measurements visible. `split`
marks separated observations, `spread` variable pairs, `drift` disagreement
with the ratio of medians, `probe` variable core speed on any worker CPU,
`tail` unstable HTTP batch p99, `startup` a file median under 5 ms, and
`client` / `load` high client or low server CPU. The probes do not measure
clock frequency directly. See [results/README.md](results/README.md).

### Balanced 10-workload view

![Speed relative to C++ across 10 workloads](charts/speed.svg)

Run `./bench summary` (or `./bench charts` to regenerate the SVGs) to
reproduce these numbers. Each workload receives equal weight (geometric mean
of unflagged speedups vs C++ `1.00×`; `s/t` shows scored vs total cases in
that workload):

| Workload | Cases | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---:|---:|---:|---:|---:|---:|
| zlib | 2 | 0.94× | 1.00× | 0.97× | 0.97× | 0.96× |
| jq | 17 | 1.15× (11/17) | 1.00× (12/17) | 1.12× (11/17) | 0.96× (12/17) | 1.06× (11/17) |
| http | 6 | 0.99× (1/6) | 1.00× (1/6) | 1.00× (1/6) | 1.00× (1/6) | 1.00× (1/6) |
| btree | 2 | 0.91× | 1.00× | 0.94× | 0.94× | 0.96× |
| bfs | 2 | 0.99× | 1.00× | 1.06× | 0.95× | 1.06× |
| raster2d | 1 | 0.77× | 1.00× | 0.98× | 0.86× | 1.01× |
| cdcl-sat | 3 | 0.94× (2/3) | 1.00× (2/3) | 0.93× (2/3) | 0.90× (2/3) | 0.99× (2/3) |
| mini-wasm | 1 | 0.94× | 1.00× | 1.00× | 0.98× | 1.12× |
| mini-sql | 1 | 0.89× | 1.00× | 1.02× | 0.92× | 1.03× |
| mini-uv | 1 | 1.07× | 1.00× | 1.11× | 1.04× | 1.07× |

### Per-case measurements

To avoid overweighting JSON (17 of 36 cases, including 6 sub-5 ms `startup`
rows), the main table shows four representative `jq` cases; all 17 JSON rows
remain below and in the [full report](results/20261225-linux-x86_64-v3-paired-v3/report.md).

| Case | Unit | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---|---:|---:|---:|---:|---:|
| zlib/silesia | ms | 1121.60 ± 2.91 (0.90×) | 1010.47 ± 3.46 (1.00×) | 1014.49 ± 1.71 (1.00×) | 1085.61 ± 1.96 (0.93×) | 1100.35 ± 1.60 (0.92×) |
| zlib/synthetic | ms | 20.11 ± 0.13 (0.98×) | 19.66 ± 0.08 (1.00×) | 20.79 ± 0.12 (0.94×) | 19.55 ± 0.10 (1.00×) | 19.82 ± 0.15 (0.99×) |
| jq/access/select/1t | ms | 33.82 ± 0.12 (1.08×) | 36.64 ± 0.32 (1.00×) | 34.14 ± 0.24 (1.07×) | 41.16 ± 0.43 (0.89×) | 36.36 ± 0.32 (1.00×) |
| jq/access/compact/4t | ms | 12.96 ± 0.09 (1.17×) | 15.11 ± 0.10 (1.00×) | 13.40 ± 0.10 (1.13×) | 14.67 ± 0.18 (1.04×) | 14.54 ± 0.10 (1.04×) |
| jq/entries/entries/1t | ms | 12.88 ± 0.07 (1.14×) | 14.71 ± 0.05 (1.00×) | 13.25 ± 0.08 (1.11×) | 15.96 ± 0.44 (0.92×) | 13.84 ± 0.04 (1.06×) |
| jq/canada/compact/1t | ms | 7.37 ± 0.08 (1.20×) | 8.88 ± 0.09 (1.00×) | 7.65 ± 0.10 (1.16×) | 10.85 ± 0.31 (0.82×) | 8.23 ± 0.12 (1.08×) |
| http/plaintext/1w | req/s | 1698752.00 ± 67056.00 (tail), p99 743.5 µs | 1664384.00 ± 53248.00 (tail), p99 750.8 µs | 1706736.00 ± 61872.00 (tail), p99 807.0 µs | 1654880.00 ± 50528.00 (tail), p99 753.3 µs | 1713088.00 ± 56800.00 (tail), p99 746.0 µs |
| http/json/1w | req/s | 1581008.00 ± 23120.00 (tail), p99 874.9 µs | 1670928.00 ± 18880.00 (tail), p99 820.7 µs | 1677648.00 ± 16960.00 (tail), p99 844.2 µs | 1603952.00 ± 23424.00 (tail), p99 852.0 µs | 1666928.00 ± 32272.00 (tail), p99 848.5 µs |
| http/health/1w | req/s | 53336.50 ± 244.50 (0.99×), p99 24.6 µs | 54030.50 ± 337.00 (1.00×), p99 24.0 µs | 54340.00 ± 129.00 (1.00×), p99 24.1 µs | 54208.50 ± 208.00 (1.00×), p99 24.2 µs | 54115.00 ± 200.00 (1.00×), p99 24.1 µs |
| http/plaintext/4w | req/s | 6878240.00 ± 37744.00 (tail), p99 385.7 µs | 6686944.00 ± 67424.00 (tail), p99 385.4 µs | 6905200.00 ± 74784.00 (tail), p99 371.9 µs | 6671792.00 ± 64672.00 (tail), p99 393.1 µs | 6919696.00 ± 42880.00 (tail), p99 364.0 µs |
| http/json/4w | req/s | 6557456.00 ± 34112.00 (tail), p99 408.2 µs | 6842160.00 ± 43088.00 (tail), p99 401.9 µs | 6975872.00 ± 54512.00 (tail), p99 388.8 µs | 6742144.00 ± 68864.00 (tail), p99 383.6 µs | 6958448.00 ± 52752.00 (tail), p99 377.2 µs |
| http/health/4w | req/s | 52613.00 ± 975.00 (split, spread, drift, tail), p99 34.3 µs | 37585.00 ± 674.50 (split, tail), p99 33.8 µs | 37641.50 ± 481.50 (split, tail), p99 33.5 µs | 40240.50 ± 3491.00 (split, drift, tail), p99 33.5 µs | 37480.50 ± 883.00 (split, tail), p99 33.5 µs |
| btree/ycsb10m-u64 | ms | 6880.08 ± 67.00 (0.89×) | 6135.28 ± 56.91 (1.00×) | 6861.87 ± 96.91 (0.90×) | 7046.90 ± 114.49 (0.88×) | 6631.73 ± 74.28 (0.93×) |
| btree/ycsb10m-key16 | ms | 8633.54 ± 163.89 (0.94×) | 8126.56 ± 138.74 (1.00×) | 8169.85 ± 124.62 (0.99×) | 8141.34 ± 182.72 (1.00×) | 8139.19 ± 161.69 (1.00×) |
| bfs/rmat20-1t | ms | 277.20 ± 4.40 (1.01×) | 279.28 ± 2.13 (1.00×) | 253.49 ± 2.77 (1.09×) | 291.65 ± 3.05 (0.96×) | 269.81 ± 1.73 (1.04×) |
| bfs/rmat20-4t | ms | 243.01 ± 6.68 (0.97×) | 230.62 ± 5.48 (1.00×) | 227.74 ± 6.21 (1.02×) | 245.07 ± 4.58 (0.95×) | 211.87 ± 2.87 (1.09×) |
| raster2d/tiger | ms | 14.32 ± 0.07 (0.77×) | 11.05 ± 0.06 (1.00×) | 11.27 ± 0.07 (0.98×) | 12.90 ± 0.03 (0.86×) | 10.99 ± 0.07 (1.01×) |
| cdcl-sat/3col120_5_2 | ms | 197.54 ± 0.87 (0.94×) | 185.59 ± 0.96 (1.00×) | 198.10 ± 0.71 (0.94×) | 204.71 ± 0.94 (0.91×) | 187.03 ± 1.46 (0.99×) |
| cdcl-sat/3col160_5_6 | ms | 102.22 ± 0.39 (0.93×) | 94.93 ± 0.33 (1.00×) | 102.03 ± 0.38 (0.93×) | 105.67 ± 0.64 (0.90×) | 95.81 ± 0.42 (0.99×) |
| cdcl-sat/3col60_5_9 | ms | 2.36 ± 0.02 (startup) | 2.79 ± 0.04 (startup) | 2.47 ± 0.02 (startup) | 2.38 ± 0.02 (startup) | 2.18 ± 0.03 (startup) |
| mini-wasm/coremark | ms | 44.26 ± 0.21 (0.94×) | 41.60 ± 0.26 (1.00×) | 41.47 ± 0.16 (1.00×) | 42.64 ± 0.60 (0.98×) | 37.32 ± 0.11 (1.12×) |
| mini-sql/tpch | ms | 86.60 ± 0.93 (0.89×) | 76.97 ± 0.86 (1.00×) | 74.90 ± 0.49 (1.02×) | 83.09 ± 0.85 (0.92×) | 75.00 ± 0.49 (1.03×) |
| mini-uv/crates-10k | ms | 50.79 ± 0.22 (1.07×) | 54.44 ± 0.15 (1.00×) | 48.83 ± 0.15 (1.11×) | 52.24 ± 0.27 (1.04×) | 50.92 ± 0.19 (1.07×) |

<details>
<summary>Remaining 13 JSON (`jq`) cases (including 6 sub-5 ms `startup`-withheld rows)</summary>

| Case | Unit | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---|---:|---:|---:|---:|---:|
| jq/access/name/1t | ms | 28.00 ± 0.14 (1.04×) | 29.17 ± 0.13 (1.00×) | 28.29 ± 0.21 (1.03×) | 33.15 ± 0.50 (0.88×) | 28.48 ± 0.26 (1.03×) |
| jq/access/name/4t | ms | 7.97 ± 0.07 (1.10×) | 8.75 ± 0.07 (1.00×) | 8.20 ± 0.07 (1.07×) | 9.24 ± 0.13 (0.94×) | 8.06 ± 0.07 (1.09×) |
| jq/access/select/4t | ms | 9.45 ± 0.11 (1.13×) | 10.62 ± 0.07 (1.00×) | 9.57 ± 0.09 (1.11×) | 11.25 ± 0.15 (0.94×) | 10.16 ± 0.09 (1.04×) |
| jq/access/compact/1t | ms | 47.92 ± 0.32 (1.15×) | 54.85 ± 0.22 (1.00×) | 49.25 ± 0.18 (1.11×) | 54.51 ± 0.45 (1.01×) | 53.57 ± 0.39 (1.03×) |
| jq/mixed/name/1t | ms | 4.58 ± 0.05 (startup) | 5.39 ± 0.06 (1.00×) | 4.85 ± 0.06 (startup) | 5.32 ± 0.04 (1.01×) | 4.78 ± 0.04 (startup) |
| jq/mixed/name/4t | ms | 1.87 ± 0.04 (startup) | 2.57 ± 0.04 (startup) | 2.08 ± 0.03 (startup) | 2.05 ± 0.03 (startup) | 1.91 ± 0.06 (startup) |
| jq/mixed/select/1t | ms | 5.25 ± 0.03 (1.25×) | 6.56 ± 0.06 (1.00×) | 5.51 ± 0.02 (1.19×) | 6.34 ± 0.06 (1.03×) | 5.72 ± 0.02 (1.14×) |
| jq/mixed/select/4t | ms | 2.08 ± 0.03 (startup) | 2.92 ± 0.05 (startup) | 2.32 ± 0.05 (startup) | 2.33 ± 0.05 (startup) | 2.16 ± 0.04 (startup) |
| jq/mixed/compact/1t | ms | 7.12 ± 0.08 (1.29×) | 9.18 ± 0.09 (1.00×) | 7.70 ± 0.05 (1.20×) | 8.26 ± 0.06 (1.11×) | 8.63 ± 0.07 (1.07×) |
| jq/mixed/compact/4t | ms | 2.52 ± 0.03 (startup) | 3.57 ± 0.05 (startup) | 2.81 ± 0.03 (startup) | 2.84 ± 0.04 (startup) | 2.89 ± 0.05 (startup) |
| jq/entries/compact/1t | ms | 13.12 ± 0.10 (1.16×) | 15.21 ± 0.14 (1.00×) | 13.62 ± 0.12 (1.12×) | 16.09 ± 0.37 (0.97×) | 14.50 ± 0.10 (1.05×) |
| jq/twitter/compact/1t | ms | 2.56 ± 0.01 (startup) | 3.28 ± 0.04 (startup) | 2.74 ± 0.02 (startup) | 3.82 ± 0.15 (startup) | 2.53 ± 0.03 (startup) |
| jq/citm_catalog/compact/1t | ms | 3.95 ± 0.04 (startup) | 4.91 ± 0.05 (startup) | 4.11 ± 0.05 (startup) | 7.64 ± 0.19 (startup) | 4.07 ± 0.04 (startup) |

</details>

## Diagnostics

### HTTP load

For four-worker plaintext and JSON, median client use ranged from
2.91–3.08 cores and median server use from 3.95–3.96.
All ten build/route combinations met both CPU criteria. `http/health/1w`
passed all stability checks cleanly (`0.99×–1.00×`, p99 `24.0–24.6 µs`),
while batch `p99_us` exceeded the `tail` limit on the five remaining routes.

[Client calibration](results/diagnostics/http/) selected four client
threads (pinned one per CPU across CPUs 4–7), 64 connections and a
32-request throughput burst. The server still buffers at most 16 replies.
Each connection drains and checks one final burst outside the rate, and
each latency run warms every connection with 32 verified batches before
recording 16,384 measured batches. [Historical wrk measurements](results/20261224-linux-x86_64-v3/report.md)
used a different load.

HTTP CPU use in cores (median server / client). Server CPU includes setup and teardown and is divided by client wall time. Client CPU covers the two-second throughput window. Health uses one connection, even with four listeners.

| Case | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---:|---:|---:|---:|---:|
| http/plaintext/1w | 0.99 / 0.82 | 0.99 / 0.81 | 0.99 / 0.85 | 0.99 / 0.80 | 0.99 / 0.86 |
| http/json/1w | 0.99 / 0.85 | 0.99 / 0.88 | 0.99 / 0.91 | 0.99 / 0.86 | 0.99 / 0.89 |
| http/health/1w | 0.58 / 0.59 | 0.57 / 0.60 | 0.57 / 0.60 | 0.57 / 0.60 | 0.57 / 0.60 |
| http/plaintext/4w | 3.96 / 3.05 | 3.96 / 2.98 | 3.96 / 3.05 | 3.95 / 2.98 | 3.95 / 3.06 |
| http/json/4w | 3.96 / 2.91 | 3.96 / 3.01 | 3.96 / 3.08 | 3.95 / 2.99 | 3.96 / 3.05 |
| http/health/4w | 0.58 / 0.59 | 0.53 / 0.55 | 0.52 / 0.55 | 0.53 / 0.55 | 0.52 / 0.55 |

### BFS traversal

The [thread traces](results/diagnostics/bfs/) show that the four-lane
implementations reuse their helpers. Blood also starts a runtime rescue
thread within the same four-CPU budget. In paired v3 all four ports reuse
per-lane frontier buffers within each root (avoiding the glibc `brk`
`systrim` faults identified in [results/diagnostics/paired-v2/bfs/](results/diagnostics/paired-v2/bfs/)).

In paired v3 the unscored block runs next to the scored BFS block with
two warmups and 15 diagnostic rounds (375 invocations, 825 CPU probes).
All five `Read + decode` and `Extra pass 1t` estimates passed all stability
gates cleanly; `Extra pass 4t` remained `spread`.

BFS diagnostic (ms, unscored). Decode includes launch and one input read. Each traversal column is the median of (eight passes − one pass) / 7 for all four roots, including per-root allocation and output. These estimates are not additive components of the scored times.

| Build | Read + decode | Extra pass 1t | Extra pass 4t |
|---|---:|---:|---:|
| blood | 188.40 | 73.30 | spread |
| cpp | 179.60 | 81.17 | spread |
| rust | 160.27 | 76.93 | spread |
| zig-safe | 176.33 | 82.89 | spread |
| zig-fast | 165.31 | 77.42 | spread |

### Build cost and size

![Build speed and binary size](charts/builds.svg)

Build budget: CPUs 0–7; up to eight C++ compiles before the link. No DWARF debug sections in any measured executable.

One release binary per configuration:

| Build | Clean s | One-file rebuild s | Stripped B | .text B |
|---|---:|---:|---:|---:|
| blood | 6.531 | 1.317 | 738816 | 627572 |
| cpp | 2.681 | 1.385 | 203816 | 178903 |
| rust | 7.984 | 5.232 | 635648 | 490415 |
| zig-safe | 19.148 | 7.677 | 411720 | 330714 |
| zig-fast | 17.343 | 5.773 | 236456 | 196553 |

### Peak memory overview

![Median peak memory (RSS, MiB)](charts/memory.svg)

## Execution and limits

The guest reported AMD EPYC, Ubuntu 24.04.5 LTS, Linux 6.18.59,
8 virtual CPUs and 16 GiB of provisioned memory. The [tool lock](env/tools.lock.json)
pins Clang/LLD 21.1.8, Rust 1.94.1 (LLVM 21.1.8), Zig 0.14.1 and Blood
0.0.21. The [collection record](results/20261225-linux-x86_64-v3-paired-v3/collection.json)
ties the returned files to the uploaded revision.

- Serial file commands use CPU 2. Four-process NDJSON, four-lane BFS
  and four-worker HTTP use CPUs 0–3. Clients use 4–7. File times include
  launch, input, computation, output and exit. Startup can dominate short
  commands, and paired v3 withholds ratios when either file median is
  under 5 ms. HTTP throughput excludes server launch.
- [Raw samples](results/20261225-linux-x86_64-v3-paired-v3/samples.jsonl) record CPU time, faults, context
  switches, per-CPU probes and worker peaks. A sum of peaks need not occur
  at one instant. The [summary](results/20261225-linux-x86_64-v3-paired-v3/summary.json)
  includes IQR, range and both ratio estimators. Repeated rounds on one
  guest are not independent host runs.
- [Environment and build records](results/20261225-linux-x86_64-v3-paired-v3/env.json) contain commands,
  dependency and input checks, and 180 separate user-mode
  profiles (branch-misses, cycles, instructions). The guest did not support last-level cache
  misses, so the full event set is marked unavailable. Missing events
  are not zero. Static symbol sizes are not execution counts.
- Build and rebuild times are single observations for each combined
  executable. The rebuild changes an observable driver version; the
  workload runs use the clean binary. Safety labels describe user code.
  Rust release arithmetic can wrap. Blood and Zig Safe check overflow.
- The [paired-v2 same-guest A/B comparison](results/diagnostics/paired-v2/)
  covers all 36 cases before and after the v2 source and build changes
  (and earlier, [results/diagnostics/implementation/](results/diagnostics/implementation/)
  covered 16 cases for v1). Both include regressions and reversals; their
  timings stay separate from this table.

## Workloads

| ID | What is measured | Independent check |
|---|---|---|
| [zlib](SPEC/01-zlib.md) | gzip inflate, Silesia and synthetic | Raw files and Python gzip |
| [jq](SPEC/02-jq.md) | Tape parser, four filters, single process and four shards | Image-pinned jq on the unsplit input |
| [http](SPEC/03-http.md) | Loopback epoll HTTP/1.1 with one or four workers | Byte oracle, slow readers, malformed requests and pipelining |
| [btree](SPEC/04-btree.md) | Build, read, update, scan and delete 10M keys at two widths | Direct-address trace replay |
| [bfs](SPEC/05-bfs.md) | Four R-MAT roots, push/pull with one or four traversal lanes | FIFO traversal, full level histograms |
| [raster2d](SPEC/06-raster2d.md) | Cubic paths, fill coverage and RGBA compositing | Integer Bernstein reference, full frame |
| [cdcl-sat](SPEC/07-cdcl-sat.md) | Parse and solve three SAT Competition coloring instances | Original clauses for SAT, RUP proof for UNSAT |
| [mini-wasm](SPEC/08-mini-wasm.md) | Validate, lower and interpret an MVP CoreMark module | Binary spec assertions, V8 return value and full exported memory |
| [mini-sql](SPEC/09-mini-sql.md) | Build column indexes, parse and run four SF 0.1 queries | SQLite over the same database and SQL text |
| [mini-uv](SPEC/10-mini-uv.md) | Parse 10K packages, solve and emit 50 project lockfiles | Independent PubGrub implementation and boundary cases |

## Reproduce

Use the unified `./bench` CLI (Python 3.11+, zero external dependencies):

```sh
./bench doctor     # Check local OS/CPU/RAM/Docker/image readiness
./bench verify     # Replay & verify the published paired-v3 receipt (< 1s, no compiler)
./bench summary    # Print the balanced 10-workload summary table
./bench charts     # Regenerate charts/{speed,builds,memory}.svg from verified receipts
./bench test       # Run the harness unit test suite
```

### Fast local iteration (`--dev` mode)

On any native `x86_64` Linux host with Docker (even with `< 8` CPUs, `< 16 GiB`
RAM, or uncommitted edits), pull the prebuilt GHCR image and run an unscored
dev pass on a subset of workloads and variants:

```sh
./bench image pull                                           # Pull ghcr.io/shomvel/lang-speed-bench:full
./bench dev mini-wasm --variants cpp rust --rounds 1         # Fast check + 1-round timing
./bench dev jq --case access/compact --rounds 3 --skip-checks
```

Dev receipts are explicitly tagged `"mode": "dev"` and rejected by
`./bench verify`, so they can never be confused with published runs.

### Full offline reproduction (published contract)

On a native `x86-64-v3` Linux host with Docker, CPUs 0–7, 16 GiB of guest RAM
and 64 GiB of writable storage:

```sh
./bench reproduce --pull results/20261225-linux-x86_64-v3-paired-v3 ./out
# Or build both Docker layers from Git history instead of pulling GHCR:
./bench reproduce results/20261225-linux-x86_64-v3-paired-v3 ./out
```

To benchmark committed changes on `HEAD`:

```sh
./bench run --out ./out                                # All 10 workloads, 25 rounds
./bench run mini-wasm mini-sql mini-uv --rounds 15     # Subset, 15 rounds
```

Choose a new destination. Reproduction verifies inputs, tool identities,
applications, schedule and oracle digests; a different CPU or host load can
change timings. See the [image guide](env/README.md) and
[receipt format and CSV export](results/README.md).
The underlying scripts (`harness/verify_results.py`, `harness/reproduce.py`,
`harness/sandbox_run.sh`, `harness/export.py`) remain directly callable.
Set `LANGBENCH_IMAGE_ID=sha256:...` to require a particular image ID.
The public run used the same installer, locked inputs and an independent
offline guest backend. Docker was additionally tested on the subsystem
pilot; those measurements stay separate.

For an isolated VM or another backend set `LANGBENCH_ADAPTER` to the path of
an executable accepting `REPO REVISION OUTPUT ROUNDS [WORKLOAD ...]`. It must
start one fresh, network-disabled guest from the locked image, upload the exact
Git archive, set `LANGBENCH_NETWORK=offline`, and run
`python3 -Bu harness/run_all.py --revision REVISION --rounds ROUNDS` with optional
`--workloads ...`. Copy the four receipts and SHA256SUMS from `out/`, check
the guest command status and hashes, destroy the instance even on error, and
return nonzero if any step fails. The launcher replays the summary and report
from the returned samples and verifies all five file roles.

Language adapters live in [harness/plugins](harness/plugins/). A plugin exposes
a variant-to-safety mapping and a build plan, and supplies a driver implementing
`EXE WORKLOAD MODE FILE [FILE ...]`. Each new language provides its own sources
beside the others. The paired-v3 contract covers the five configurations
listed in the [rules](SPEC/rules.md). A new contender needs a corresponding
build plan, safety and dependency checks and a balanced schedule.
