# lang-speed-bench

**Aligned Native** compares four languages across ten workloads on Linux
x86-64-v3. The algorithm, inputs, operations and required output are fixed.
Each language can use its own types, standard containers and control flow.
C++ is the reference. Rust and Blood each have one release configuration;
Zig runs the same source with safety checks both on and off.

[Paired v4 report](results/20261225-linux-x86_64-v3-paired-v4/report.md) · [Raw data](results/20261225-linux-x86_64-v3-paired-v4/) · [Reproduce](#reproduce) ·
[Rules](SPEC/rules.md) · [Fairness](SPEC/fairness.md) ·
[Implementation & reference patterns](SPEC/alignment.md) · [All runs](results/README.md)

## Results · paired v4

One offline guest built [the measured revision](https://github.com/Shomvel/lang-speed-bench/tree/71551985304f1550eea324c2f84f2e7feb55f17b).
Every build passed **111 independent checks**, including 26 expected
rejections. For each of **33 balanced cases** (spanning **400+ real public
samples**: 105 SVGs, 101 Wasm 1.0 MVP modules, 100 verbatim SAT Competition
formulas, 300 Crates/PyPI dependency resolution projects, TPC-H SF 0.25,
high-diameter road + RMAT-20 graphs, and 4M-key B+ trees) the harness
discarded two warmups per build, then collected 25 rounds with balanced
execution order. All **4,125 samples**, **6,000 worker-CPU probes**,
**8,192,000 latency batches** and **375 warmed BFS diagnostic invocations**
are retained. Paired v4 retains the `paired-v3` symmetric idiomatic
optimizations and Blood `--lto thin`, eliminates all `<5 ms` cases, expands
every single-case workload into 3–4 real multi-sample suites, and decouples
HTTP batch `p99` jitter (`tail`) so it marks the latency column without
withholding stable throughput ratios. For earlier revisions, see the
[historical v3 report](results/20261225-linux-x86_64-v3-paired-v3/report.md),
[historical v2 report](results/20261224-linux-x86_64-v3-paired-v2/report.md),
and [historical v1 report](results/20261224-linux-x86_64-v3-paired-v1/report.md).

Read each cell as **median ± median absolute deviation (MAD)**. A ratio
above 1 favors the candidate. We take the median of same-round ratios:
C++ time / candidate time for file commands, candidate rate / C++ rate
for HTTP. The ratio can differ from
dividing the displayed medians. HTTP p99 is the median of 25 separately
measured batch p99s (16 requests per batch).

The [paired-v4 rules](SPEC/rules.md#paired-comparisons-paired-v4--paired-v3--paired-v2)
scored **132 of 132 (100%)** comparisons against C++ across **all 10 workloads**
(**0 withheld**, **0 `startup`**, **0 `probe`**, **0 `split`**, **0 `spread`**,
**0 `drift`**, **0 `client`**, **0 `load`**; 13 HTTP p99 latency cells carry
`(tail)` in `latency_flags` without withholding throughput ratios).
See [results/README.md](results/README.md).

### Balanced 10-workload view

![Speed relative to C++ across 10 workloads](charts/speed.svg)

Run `./bench summary` (or `./bench charts` to regenerate the SVGs) to
reproduce these numbers. Each workload receives equal weight (geometric mean
of unflagged speedups vs C++ `1.00×`; all 33 cases are scored across all 5
builds):

| Workload | Cases | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---:|---:|---:|---:|---:|---:|
| zlib | 2 | 0.94× | 1.00× | 0.97× | 0.97× | 0.96× |
| jq | 5 | 1.15× | 1.00× | 1.10× | 0.94× | 1.04× |
| http | 4 | 0.99× | 1.00× | 1.03× | 0.98× | 1.03× |
| btree | 2 | 0.91× | 1.00× | 0.95× | 0.95× | 0.98× |
| bfs | 3 | 0.97× | 1.00× | 1.04× | 0.92× | 1.03× |
| raster2d | 4 | 0.62× | 1.00× | 0.93× | 0.65× | 0.96× |
| cdcl-sat | 3 | 0.91× | 1.00× | 0.92× | 0.89× | 0.99× |
| mini-wasm | 4 | 0.84× | 1.00× | 0.90× | 0.89× | 1.03× |
| mini-sql | 3 | 0.94× | 1.00× | 1.04× | 0.96× | 1.03× |
| mini-uv | 3 | 0.97× | 1.00× | 0.96× | 0.92× | 1.00× |

### Per-case measurements (all 33 cases)

| Case | Unit | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---|---:|---:|---:|---:|---:|
| zlib/silesia | ms | 1121.72 ± 8.06 (0.90×) | 1008.06 ± 3.05 (1.00×) | 1016.08 ± 3.91 (0.99×) | 1086.29 ± 6.79 (0.93×) | 1096.67 ± 4.94 (0.92×) |
| zlib/synthetic | ms | 19.96 ± 0.06 (0.98×) | 19.55 ± 0.06 (1.00×) | 20.67 ± 0.06 (0.95×) | 19.40 ± 0.04 (1.01×) | 19.66 ± 0.06 (1.00×) |
| jq/access/name/1t | ms | 27.80 ± 0.08 (1.05×) | 29.21 ± 0.27 (1.00×) | 28.19 ± 0.13 (1.03×) | 32.91 ± 0.41 (0.89×) | 28.26 ± 0.12 (1.03×) |
| jq/access/name/4t | ms | 7.74 ± 0.05 (1.11×) | 8.58 ± 0.06 (1.00×) | 7.92 ± 0.05 (1.09×) | 8.89 ± 0.08 (0.97×) | 7.84 ± 0.08 (1.10×) |
| jq/access/compact/1t | ms | 47.26 ± 0.28 (1.15×) | 54.71 ± 0.60 (1.00×) | 48.79 ± 0.27 (1.12×) | 54.17 ± 0.68 (1.01×) | 53.66 ± 0.27 (1.01×) |
| jq/access/compact/4t | ms | 12.67 ± 0.11 (1.18×) | 14.97 ± 0.09 (1.00×) | 13.16 ± 0.07 (1.14×) | 14.23 ± 0.15 (1.05×) | 14.30 ± 0.10 (1.04×) |
| jq/corpus-batch/compact/1t | ms | 19.64 ± 0.14 (1.25×) | 24.58 ± 0.18 (1.00×) | 21.85 ± 0.17 (1.12×) | 30.65 ± 0.34 (0.81×) | 23.80 ± 0.15 (1.04×) |
| http/plaintext/1w | req/s | 1661376.00 ± 31888.00 (1.04×), p99 867.5 µs | 1589936.00 ± 20640.00 (1.00×), p99 863.3 µs | 1652240.00 ± 16352.00 (1.04×), p99 853.9 µs | 1570240.00 ± 23168.00 (0.99×), p99 864.3 µs | 1667904.00 ± 28416.00 (1.04×), p99 856.0 µs (tail) |
| http/json/1w | req/s | 1556864.00 ± 18864.00 (0.95×), p99 882.9 µs (tail) | 1635248.00 ± 26720.00 (1.00×), p99 837.9 µs | 1679376.00 ± 23776.00 (1.02×), p99 818.1 µs | 1592096.00 ± 32928.00 (0.96×), p99 858.7 µs | 1657536.00 ± 19808.00 (1.01×), p99 827.0 µs (tail) |
| http/plaintext/4w | req/s | 6764288.00 ± 48144.00 (1.03×), p99 392.7 µs (tail) | 6577776.00 ± 31968.00 (1.00×), p99 381.3 µs (tail) | 6813408.00 ± 49968.00 (1.03×), p99 375.3 µs (tail) | 6579120.00 ± 30528.00 (1.00×), p99 390.5 µs (tail) | 6843856.00 ± 47360.00 (1.04×), p99 383.5 µs (tail) |
| http/json/4w | req/s | 6443232.00 ± 57360.00 (0.95×), p99 414.2 µs (tail) | 6772592.00 ± 79744.00 (1.00×), p99 383.3 µs (tail) | 6933264.00 ± 51392.00 (1.03×), p99 388.8 µs (tail) | 6597504.00 ± 84400.00 (0.97×), p99 402.4 µs (tail) | 6874688.00 ± 75440.00 (1.02×), p99 381.0 µs (tail) |
| btree/ycsb4m-u64 | ms | 2136.43 ± 10.65 (0.89×) | 1896.24 ± 11.87 (1.00×) | 2068.66 ± 10.91 (0.92×) | 2095.29 ± 16.61 (0.91×) | 1995.28 ± 29.22 (0.95×) |
| btree/ycsb4m-key16 | ms | 2715.30 ± 21.73 (0.93×) | 2530.45 ± 16.63 (1.00×) | 2539.96 ± 9.38 (1.00×) | 2550.44 ± 15.40 (0.99×) | 2509.62 ± 18.00 (1.01×) |
| bfs/rmat20-1t | ms | 265.76 ± 4.10 (1.02×) | 270.74 ± 2.31 (1.00×) | 243.40 ± 2.01 (1.11×) | 279.59 ± 2.65 (0.97×) | 259.94 ± 1.30 (1.04×) |
| bfs/rmat20-4t | ms | 239.23 ± 3.36 (0.94×) | 225.61 ± 2.23 (1.00×) | 229.15 ± 7.53 (1.00×) | 244.02 ± 6.78 (0.92×) | 207.06 ± 1.90 (1.08×) |
| bfs/road-grid-1t | ms | 142.71 ± 1.53 (0.96×) | 136.67 ± 0.98 (1.00×) | 134.22 ± 1.56 (1.02×) | 156.65 ± 0.87 (0.87×) | 139.23 ± 0.95 (0.98×) |
| raster2d/tiger | ms | 14.39 ± 0.06 (0.78×) | 11.15 ± 0.04 (1.00×) | 11.37 ± 0.07 (0.99×) | 13.00 ± 0.06 (0.86×) | 11.07 ± 0.07 (1.01×) |
| raster2d/noto-emoji-50 | ms | 75.56 ± 0.16 (0.65×) | 49.23 ± 0.16 (1.00×) | 52.63 ± 0.40 (0.94×) | 70.14 ± 0.23 (0.70×) | 52.15 ± 0.18 (0.94×) |
| raster2d/resvg-alpha-50 | ms | 43.36 ± 0.10 (0.43×) | 18.80 ± 0.08 (1.00×) | 23.20 ± 0.09 (0.81×) | 43.09 ± 0.14 (0.44×) | 19.88 ± 0.09 (0.95×) |
| raster2d/vgcpu-dense | ms | 116.24 ± 0.26 (0.68×) | 79.44 ± 0.16 (1.00×) | 81.11 ± 0.40 (0.98×) | 116.73 ± 0.42 (0.68×) | 84.54 ± 0.62 (0.94×) |
| cdcl-sat/crafted-40 | ms | 661.02 ± 2.30 (0.91×) | 602.26 ± 2.18 (1.00×) | 653.12 ± 3.02 (0.92×) | 677.55 ± 5.56 (0.89×) | 602.28 ± 2.13 (1.00×) |
| cdcl-sat/industrial-40 | ms | 562.76 ± 1.00 (0.90×) | 505.57 ± 2.11 (1.00×) | 553.14 ± 2.40 (0.92×) | 571.49 ± 2.89 (0.88×) | 511.08 ± 2.19 (0.99×) |
| cdcl-sat/unsat-20 | ms | 386.63 ± 1.85 (0.91×) | 350.80 ± 1.37 (1.00×) | 379.97 ± 1.35 (0.92×) | 397.26 ± 2.29 (0.88×) | 353.98 ± 1.34 (0.99×) |
| mini-wasm/coremark | ms | 44.34 ± 0.15 (0.94×) | 41.72 ± 0.25 (1.00×) | 41.61 ± 0.06 (1.00×) | 42.87 ± 0.26 (0.98×) | 37.58 ± 0.23 (1.11×) |
| mini-wasm/polybench-30 | ms | 535.13 ± 9.36 (0.78×) | 417.92 ± 4.59 (1.00×) | 539.05 ± 2.00 (0.78×) | 534.31 ± 3.74 (0.79×) | 437.13 ± 2.74 (0.96×) |
| mini-wasm/algorithms-45 | ms | 630.15 ± 11.71 (0.79×) | 502.33 ± 5.04 (1.00×) | 593.40 ± 6.96 (0.84×) | 588.13 ± 5.05 (0.86×) | 508.13 ± 1.51 (0.98×) |
| mini-wasm/systems-25 | ms | 417.39 ± 4.87 (0.85×) | 352.11 ± 3.00 (1.00×) | 364.79 ± 3.38 (0.97×) | 362.48 ± 1.49 (0.97×) | 331.11 ± 3.70 (1.06×) |
| mini-sql/scan-agg | ms | 181.81 ± 2.19 (0.86×) | 158.00 ± 1.17 (1.00×) | 154.75 ± 1.34 (1.03×) | 173.85 ± 2.46 (0.91×) | 153.53 ± 1.53 (1.02×) |
| mini-sql/hash-join | ms | 122.27 ± 0.77 (0.99×) | 120.92 ± 1.39 (1.00×) | 116.87 ± 0.94 (1.04×) | 123.07 ± 2.20 (0.98×) | 115.76 ± 1.15 (1.04×) |
| mini-sql/string-join | ms | 124.62 ± 0.86 (0.97×) | 120.94 ± 1.56 (1.00×) | 114.57 ± 0.81 (1.05×) | 122.43 ± 1.36 (0.98×) | 116.20 ± 0.54 (1.03×) |
| mini-uv/crates-100 | ms | 51.54 ± 0.18 (1.07×) | 55.42 ± 0.29 (1.00×) | 49.70 ± 0.13 (1.11×) | 53.78 ± 0.52 (1.03×) | 52.04 ± 0.27 (1.06×) |
| mini-uv/pypi-100 | ms | 118.87 ± 0.45 (0.95×) | 112.32 ± 0.42 (1.00×) | 120.47 ± 1.43 (0.93×) | 127.32 ± 0.99 (0.88×) | 112.28 ± 0.77 (1.00×) |
| mini-uv/pypi-backtrack | ms | 293.05 ± 2.91 (0.90×) | 265.47 ± 2.01 (1.00×) | 312.42 ± 7.69 (0.85×) | 309.71 ± 2.70 (0.86×) | 277.97 ± 4.40 (0.95×) |

## Diagnostics

### HTTP load

For four-worker plaintext and JSON, median client use ranged from
2.87–3.07 cores and median server use from 3.95–3.96.
All twenty build/route combinations met both CPU and throughput stability
criteria and are scored cleanly (`0.95×–1.04×`).

[Client calibration](results/diagnostics/http/) selected four client
threads (pinned one per CPU across CPUs 4–7), 64 connections and a
32-request throughput burst. The server still buffers at most 16 replies.
Each connection drains and checks one final burst outside the rate, and
each latency run warms every connection with 32 verified batches before
recording 16,384 measured batches. [Historical wrk measurements](results/20261224-linux-x86_64-v3/report.md)
used a different load.

HTTP CPU use in cores (median server / client). Server CPU includes setup and teardown and is divided by client wall time. Client CPU covers the two-second throughput window.

| Case | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---:|---:|---:|---:|---:|
| http/plaintext/1w | 0.99 / 0.88 | 0.99 / 0.87 | 0.99 / 0.90 | 0.99 / 0.86 | 0.99 / 0.91 |
| http/json/1w | 0.99 / 0.82 | 0.99 / 0.87 | 0.99 / 0.89 | 0.99 / 0.86 | 0.99 / 0.89 |
| http/plaintext/4w | 3.96 / 3.04 | 3.95 / 2.96 | 3.96 / 3.04 | 3.96 / 2.95 | 3.96 / 3.06 |
| http/json/4w | 3.95 / 2.87 | 3.96 / 2.99 | 3.96 / 3.07 | 3.96 / 2.93 | 3.96 / 3.05 |

### BFS traversal

The [thread traces](results/diagnostics/bfs/) show that the four-lane
implementations reuse their helpers. Blood also starts a runtime rescue
thread within the same four-CPU budget. All four ports reuse
per-lane frontier buffers within each root (avoiding the glibc `brk`
`systrim` faults identified in [results/diagnostics/paired-v2/bfs/](results/diagnostics/paired-v2/bfs/)).

The unscored block runs next to the scored BFS block with
two warmups and 15 diagnostic rounds (375 invocations, 825 CPU probes).
All five `Read + decode` and `Extra pass 1t` estimates passed all stability
gates cleanly, along with three of five `Extra pass 4t` estimates.

BFS diagnostic (ms, unscored). Decode includes launch and one input read. Each traversal column is the median of (eight passes − one pass) / 7 for all four roots, including per-root allocation and output. These estimates are not additive components of the scored times.

| Build | Read + decode | Extra pass 1t | Extra pass 4t |
|---|---:|---:|---:|
| blood | 187.10 | 69.86 | 24.32 |
| cpp | 177.56 | 77.43 | 26.52 |
| rust | 159.67 | 73.02 | spread |
| zig-safe | 179.17 | 78.78 | drift |
| zig-fast | 161.81 | 72.64 | 23.46 |

### Build cost and size

![Build speed and binary size](charts/builds.svg)

Build budget: CPUs 0–7; up to eight C++ compiles before the link. No DWARF debug sections in any measured executable.

One release binary per configuration:

| Build | Clean s | One-file rebuild s | Stripped B | .text B |
|---|---:|---:|---:|---:|
| blood | 6.328 | 1.317 | 738816 | 627572 |
| cpp | 2.527 | 1.290 | 203816 | 178903 |
| rust | 7.383 | 5.231 | 635648 | 490415 |
| zig-safe | 19.054 | 7.627 | 411720 | 330714 |
| zig-fast | 17.195 | 5.824 | 236456 | 196553 |

### Peak memory overview

![Median peak memory (RSS, MiB)](charts/memory.svg)

## Execution and limits

The guest reported AMD EPYC, Ubuntu 24.04.5 LTS, Linux 6.18.59,
8 virtual CPUs and 16 GiB of provisioned memory. The [tool lock](env/tools.lock.json)
pins Clang/LLD 21.1.8, Rust 1.94.1 (LLVM 21.1.8), Zig 0.14.1 and Blood
0.0.21. The [collection record](results/20261225-linux-x86_64-v3-paired-v4/collection.json)
ties the returned files to the uploaded revision.

- Serial file commands use CPU 2. Four-process NDJSON, four-lane BFS
  and four-worker HTTP use CPUs 0–3. Clients use 4–7. File times include
  launch, input, computation, output and exit. Startup can dominate short
  commands, and paired v4 withholds ratios when either file median is
  under 5 ms (0 cases triggered in v4). HTTP throughput excludes server launch.
- [Raw samples](results/20261225-linux-x86_64-v3-paired-v4/samples.jsonl) record CPU time, faults, context
  switches, per-CPU probes and worker peaks. A sum of peaks need not occur
  at one instant. The [summary](results/20261225-linux-x86_64-v3-paired-v4/summary.json)
  includes IQR, range and both ratio estimators. Repeated rounds on one
  guest are not independent host runs.
- [Environment and build records](results/20261225-linux-x86_64-v3-paired-v4/env.json) contain commands,
  dependency and input checks, and 165 separate user-mode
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
| [btree](SPEC/04-btree.md) | Build, read, update, scan and delete 4M keys at two widths (`u64`, `key16`) | Direct-address trace replay + root collapse check |
| [bfs](SPEC/05-bfs.md) | RMAT-20 (1t/4t push/pull) + 720×720 planar `road-grid` (pure top-down) | FIFO traversal, full level histograms |
| [raster2d](SPEC/06-raster2d.md) | Cubic paths, fill coverage and RGBA compositing across 105 real SVGs (4 suites) | Integer Bernstein reference, full RGBA frames |
| [cdcl-sat](SPEC/07-cdcl-sat.md) | Parse and solve 100 verbatim SAT Competition CNFs (`crafted-40`, `industrial-40`, `unsat-20`) | Original clauses for 80 SAT, RUP proofs for 20 UNSAT |
| [mini-wasm](SPEC/08-mini-wasm.md) | Validate, lower and interpret 101 Wasm 1.0 MVP modules (`coremark`, `polybench-30`, `algorithms-45`, `systems-25`) | Binary spec assertions + Node 22 / V8 checksums & memory |
| [mini-sql](SPEC/09-mini-sql.md) | Build column indexes, parse and run TPC-H SF 0.25 split (`scan-agg`, `hash-join`, `string-join`) | SQLite over the same databases and SQL text |
| [mini-uv](SPEC/10-mini-uv.md) | Parse and solve 300 real projects across 10K crates + 764 real PyPI pkgs + high-backtrack conflicts | Independent Rust `pubgrub` crate and boundary cases |

## Reproduce

Use the unified `./bench` CLI (Python 3.11+, zero external dependencies):

```sh
./bench doctor     # Check local OS/CPU/RAM/Docker/image readiness
./bench verify     # Replay & verify the published paired-v4 receipt (< 1s, no compiler)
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
./bench reproduce --pull results/20261225-linux-x86_64-v3-paired-v4 ./out
# Or build both Docker layers from Git history instead of pulling GHCR:
./bench reproduce results/20261225-linux-x86_64-v3-paired-v4 ./out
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
beside the others. The paired-v4 contract covers the five configurations
listed in the [rules](SPEC/rules.md). A new contender needs a corresponding
build plan, safety and dependency checks and a balanced schedule.
