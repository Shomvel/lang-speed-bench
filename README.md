# lang-speed-bench

**Aligned Native** compares four languages across ten workloads on Linux
x86-64-v3. The algorithm, inputs, operations and required output are fixed.
Each language can use its own types, standard containers and control flow.
C++ is the timing baseline. Rust and Blood each have one release configuration;
Zig runs the same source with safety checks both on and off.

[Paired v4 report](results/20261225-linux-x86_64-v3-paired-v4/report.md) · [Raw data](results/20261225-linux-x86_64-v3-paired-v4/) · [Reproduce](#reproduce) ·
[Rules](SPEC/rules.md) · [Fairness](SPEC/fairness.md) ·
[Implementation references](SPEC/alignment.md#implementation-references) · [All runs](results/README.md)

## Results · paired v4

One offline guest built [the measured revision](https://github.com/Shomvel/lang-speed-bench/tree/d89f5ced65896f945ddbefd5c0030bb067f42cb1).
The [subsequent C++ decoder changes](SPEC/alignment.md#fixed-size-input-buffers)
are not included in these scores.
Every build passed **111 independent checks**, including 26 expected
rejections. For each of **33 balanced cases** (spanning **400+ real public
samples**: 105 SVGs, 101 Wasm 1.0 MVP modules, 100 verbatim SAT Competition
formulas, 300 dependency resolution roots, TPC-H SF 0.25,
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
| zlib | 2 | 0.94× | 1.00× | 0.96× | 0.97× | 0.96× |
| jq | 5 | 1.15× | 1.00× | 1.09× | 0.94× | 1.04× |
| http | 4 | 0.99× | 1.00× | 1.05× | 0.98× | 1.03× |
| btree | 2 | 0.90× | 1.00× | 0.95× | 0.95× | 0.97× |
| bfs | 3 | 1.06× | 1.00× | 1.04× | 0.93× | 1.04× |
| raster2d | 4 | 0.62× | 1.00× | 0.96× | 0.65× | 0.96× |
| cdcl-sat | 3 | 0.91× | 1.00× | 0.92× | 0.89× | 1.00× |
| mini-wasm | 4 | 0.89× | 1.00× | 0.92× | 0.89× | 1.03× |
| mini-sql | 3 | 1.01× | 1.00× | 1.06× | 0.98× | 1.06× |
| mini-uv | 3 | 0.98× | 1.00× | 0.96× | 0.93× | 1.01× |

### Per-case measurements (all 33 cases)

| Case | Unit | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---|---:|---:|---:|---:|---:|
| zlib/silesia | ms | 1128.62 ± 8.87 (0.90×) | 1015.29 ± 7.45 (1.00×) | 1035.45 ± 8.15 (0.98×) | 1092.80 ± 7.94 (0.93×) | 1109.86 ± 9.64 (0.92×) |
| zlib/synthetic | ms | 20.04 ± 0.06 (0.98×) | 19.65 ± 0.03 (1.00×) | 20.75 ± 0.09 (0.95×) | 19.55 ± 0.13 (1.01×) | 19.71 ± 0.03 (1.00×) |
| jq/access/name/1t | ms | 28.60 ± 0.33 (1.05×) | 29.97 ± 0.32 (1.00×) | 28.86 ± 0.39 (1.04×) | 33.68 ± 0.38 (0.89×) | 29.23 ± 0.30 (1.03×) |
| jq/access/name/4t | ms | 8.09 ± 0.14 (1.11×) | 8.91 ± 0.16 (1.00×) | 8.15 ± 0.12 (1.09×) | 9.27 ± 0.16 (0.97×) | 8.11 ± 0.15 (1.10×) |
| jq/access/compact/1t | ms | 47.84 ± 0.57 (1.16×) | 54.92 ± 0.46 (1.00×) | 50.41 ± 0.35 (1.10×) | 55.04 ± 0.68 (1.00×) | 54.40 ± 0.40 (1.01×) |
| jq/access/compact/4t | ms | 12.91 ± 0.20 (1.19×) | 15.39 ± 0.31 (1.00×) | 13.52 ± 0.12 (1.12×) | 14.65 ± 0.29 (1.05×) | 14.41 ± 0.12 (1.05×) |
| jq/corpus-batch/compact/1t | ms | 19.74 ± 0.08 (1.24×) | 24.60 ± 0.16 (1.00×) | 22.48 ± 0.16 (1.09×) | 30.95 ± 0.58 (0.80×) | 23.93 ± 0.17 (1.03×) |
| http/plaintext/1w | req/s | 1663344.00 ± 16320.00 (1.03×), p99 890.2 µs | 1604400.00 ± 15904.00 (1.00×), p99 874.2 µs | 1697344.00 ± 20816.00 (1.06×), p99 868.1 µs | 1592160.00 ± 18512.00 (0.99×), p99 845.5 µs (tail) | 1667408.00 ± 16336.00 (1.04×), p99 856.8 µs |
| http/json/1w | req/s | 1571232.00 ± 22544.00 (0.96×), p99 867.1 µs | 1629200.00 ± 12800.00 (1.00×), p99 853.5 µs | 1702992.00 ± 22688.00 (1.05×), p99 870.6 µs (tail) | 1584304.00 ± 24272.00 (0.97×), p99 880.5 µs (tail) | 1668464.00 ± 18144.00 (1.02×), p99 858.0 µs |
| http/plaintext/4w | req/s | 6781024.00 ± 42016.00 (1.02×), p99 389.3 µs (tail) | 6643056.00 ± 63056.00 (1.00×), p99 403.5 µs (tail) | 6935536.00 ± 40496.00 (1.04×), p99 378.9 µs (tail) | 6624992.00 ± 56080.00 (1.00×), p99 384.6 µs (tail) | 6880016.00 ± 53920.00 (1.04×), p99 379.8 µs (tail) |
| http/json/4w | req/s | 6448048.00 ± 53776.00 (0.96×), p99 412.5 µs (tail) | 6723520.00 ± 36528.00 (1.00×), p99 380.0 µs (tail) | 6994688.00 ± 34608.00 (1.04×), p99 375.8 µs (tail) | 6558096.00 ± 37184.00 (0.97×), p99 397.2 µs (tail) | 6879984.00 ± 52928.00 (1.02×), p99 387.8 µs (tail) |
| btree/ycsb4m-u64 | ms | 2099.18 ± 11.97 (0.88×) | 1854.35 ± 8.69 (1.00×) | 2041.08 ± 15.42 (0.91×) | 2064.53 ± 23.34 (0.90×) | 1959.70 ± 18.15 (0.94×) |
| btree/ycsb4m-key16 | ms | 2734.86 ± 34.05 (0.92×) | 2523.46 ± 16.49 (1.00×) | 2550.39 ± 25.90 (1.00×) | 2535.83 ± 20.29 (1.00×) | 2507.17 ± 22.43 (1.00×) |
| bfs/rmat20-1t | ms | 244.04 ± 3.68 (1.13×) | 275.79 ± 2.68 (1.00×) | 250.32 ± 4.94 (1.10×) | 284.36 ± 4.03 (0.97×) | 263.42 ± 2.13 (1.04×) |
| bfs/rmat20-4t | ms | 212.88 ± 4.31 (1.07×) | 227.93 ± 3.11 (1.00×) | 229.63 ± 7.74 (1.00×) | 243.92 ± 6.74 (0.94×) | 210.55 ± 3.98 (1.09×) |
| bfs/road-grid-1t | ms | 143.05 ± 1.58 (0.97×) | 139.51 ± 1.50 (1.00×) | 137.59 ± 2.59 (1.01×) | 160.16 ± 3.02 (0.87×) | 140.15 ± 1.19 (0.99×) |
| raster2d/tiger | ms | 14.40 ± 0.05 (0.77×) | 11.18 ± 0.05 (1.00×) | 11.21 ± 0.11 (1.00×) | 12.99 ± 0.04 (0.86×) | 11.14 ± 0.10 (1.01×) |
| raster2d/noto-emoji-50 | ms | 76.10 ± 0.50 (0.65×) | 49.26 ± 0.23 (1.00×) | 52.67 ± 0.32 (0.93×) | 70.26 ± 0.45 (0.70×) | 52.16 ± 0.20 (0.95×) |
| raster2d/resvg-alpha-50 | ms | 43.37 ± 0.14 (0.43×) | 18.84 ± 0.08 (1.00×) | 20.08 ± 0.06 (0.94×) | 43.11 ± 0.16 (0.44×) | 19.83 ± 0.06 (0.95×) |
| raster2d/vgcpu-dense | ms | 117.44 ± 1.17 (0.68×) | 80.31 ± 0.89 (1.00×) | 82.03 ± 0.45 (0.98×) | 116.67 ± 0.78 (0.69×) | 84.56 ± 0.48 (0.94×) |
| cdcl-sat/crafted-40 | ms | 660.74 ± 3.32 (0.92×) | 604.89 ± 1.62 (1.00×) | 652.24 ± 1.87 (0.93×) | 673.27 ± 1.95 (0.90×) | 604.51 ± 2.39 (1.00×) |
| cdcl-sat/industrial-40 | ms | 562.83 ± 2.21 (0.90×) | 510.09 ± 2.34 (1.00×) | 554.52 ± 2.38 (0.92×) | 572.04 ± 2.84 (0.89×) | 512.71 ± 2.55 (1.00×) |
| cdcl-sat/unsat-20 | ms | 386.93 ± 1.66 (0.91×) | 351.70 ± 2.01 (1.00×) | 382.83 ± 2.27 (0.92×) | 395.26 ± 1.45 (0.89×) | 353.01 ± 1.02 (1.00×) |
| mini-wasm/coremark | ms | 42.96 ± 0.47 (0.97×) | 41.71 ± 0.22 (1.00×) | 40.82 ± 0.30 (1.02×) | 42.86 ± 0.51 (0.98×) | 37.52 ± 0.20 (1.11×) |
| mini-wasm/polybench-30 | ms | 503.67 ± 12.15 (0.83×) | 415.11 ± 4.61 (1.00×) | 512.59 ± 13.97 (0.80×) | 526.73 ± 8.79 (0.79×) | 431.81 ± 3.80 (0.97×) |
| mini-wasm/algorithms-45 | ms | 582.71 ± 7.13 (0.85×) | 495.03 ± 4.49 (1.00×) | 575.71 ± 21.22 (0.87×) | 582.95 ± 3.47 (0.85×) | 504.71 ± 3.52 (0.98×) |
| mini-wasm/systems-25 | ms | 379.25 ± 5.44 (0.94×) | 353.71 ± 2.88 (1.00×) | 357.66 ± 8.30 (1.00×) | 364.38 ± 3.69 (0.97×) | 334.12 ± 4.94 (1.06×) |
| mini-sql/scan-agg | ms | 174.95 ± 2.31 (0.93×) | 160.04 ± 1.06 (1.00×) | 153.12 ± 1.16 (1.04×) | 173.49 ± 2.87 (0.94×) | 152.72 ± 1.17 (1.05×) |
| mini-sql/hash-join | ms | 116.45 ± 1.03 (1.08×) | 124.73 ± 0.99 (1.00×) | 118.50 ± 1.82 (1.07×) | 124.21 ± 2.13 (1.01×) | 116.69 ± 0.97 (1.07×) |
| mini-sql/string-join | ms | 118.66 ± 1.04 (1.04×) | 122.93 ± 0.84 (1.00×) | 113.55 ± 0.59 (1.08×) | 124.12 ± 2.36 (1.00×) | 116.03 ± 0.99 (1.06×) |
| mini-uv/crates-100 | ms | 52.12 ± 0.63 (1.04×) | 54.52 ± 0.56 (1.00×) | 50.71 ± 0.94 (1.07×) | 54.31 ± 0.81 (1.00×) | 52.35 ± 0.89 (1.04×) |
| mini-uv/pypi-100 | ms | 123.52 ± 0.96 (0.96×) | 118.77 ± 0.95 (1.00×) | 130.07 ± 1.46 (0.91×) | 131.62 ± 1.27 (0.90×) | 116.06 ± 0.96 (1.03×) |
| mini-uv/pypi-backtrack | ms | 290.85 ± 3.63 (0.93×) | 271.07 ± 2.71 (1.00×) | 304.18 ± 3.74 (0.89×) | 304.43 ± 3.80 (0.88×) | 274.15 ± 2.39 (0.98×) |

## Diagnostics

### HTTP load

For four-worker plaintext and JSON, median client use ranged from
2.92–3.16 cores and median server use from 3.95–3.96.
All twenty build/route combinations met both CPU and throughput stability
criteria and are scored cleanly (`0.96×–1.06×`).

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
| http/plaintext/1w | 0.99 / 0.91 | 0.99 / 0.88 | 0.99 / 0.93 | 0.99 / 0.89 | 0.99 / 0.93 |
| http/json/1w | 0.99 / 0.85 | 0.99 / 0.90 | 0.99 / 0.93 | 0.99 / 0.86 | 0.99 / 0.91 |
| http/plaintext/4w | 3.95 / 3.06 | 3.96 / 2.98 | 3.96 / 3.12 | 3.95 / 2.99 | 3.95 / 3.08 |
| http/json/4w | 3.95 / 2.92 | 3.96 / 3.05 | 3.96 / 3.16 | 3.96 / 2.98 | 3.96 / 3.10 |

### BFS traversal

The [thread traces](results/diagnostics/bfs/) show that the four-lane
implementations reuse their helpers. Blood also starts a runtime rescue
thread within the same four-CPU budget. In paired v4, C++, Rust and Zig
reuse each lane's discovery queue across levels of a root. Blood reuses
the queue in `1t`; in `4t` each lane returns a fresh queue per level.
The [allocation diagnostic](results/diagnostics/paired-v2/bfs/) explains
why queue lifetimes can affect traversal time.

The unscored block runs next to the scored BFS block with
two warmups and 15 diagnostic rounds (375 invocations, 825 CPU probes).
All five `Read + decode` and `Extra pass 1t` estimates passed all stability
gates cleanly, along with three of five `Extra pass 4t` estimates.

BFS diagnostic (ms, unscored). Decode includes launch and one input read. Each traversal column is the median of (eight passes − one pass) / 7 for all four roots, including per-root allocation and output. These estimates are not additive components of the scored times.

| Build | Read + decode | Extra pass 1t | Extra pass 4t |
|---|---:|---:|---:|
| blood | 162.43 | 67.99 | spread |
| cpp | 177.70 | 76.39 | 37.30 |
| rust | 161.36 | 74.49 | spread |
| zig-safe | 174.55 | 77.39 | 39.66 |
| zig-fast | 163.43 | 72.51 | 35.92 |

### Build cost and size

![Build speed and binary size](charts/builds.svg)

Build budget: CPUs 0–7; up to eight C++ compiles before the link. No DWARF debug sections in any measured executable.

One release binary per configuration:

| Build | Clean s | One-file rebuild s | Stripped B | .text B |
|---|---:|---:|---:|---:|
| blood | 6.036 | 1.216 | 737664 | 626484 |
| cpp | 2.472 | 1.282 | 204312 | 179399 |
| rust | 7.180 | 4.772 | 633920 | 489423 |
| zig-safe | 19.099 | 7.476 | 411720 | 330714 |
| zig-fast | 17.242 | 5.724 | 236456 | 196553 |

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

The ID links to the algorithm and input contract. **Sources** compares
specific upstream functions with the four ports and explains where they
differ. The independent check determines whether the output is correct.

| ID | What is measured | Independent check | Implementation notes |
|---|---|---|---|
| [zlib](SPEC/01-zlib.md) | gzip inflate, Silesia and synthetic | Raw files and Python gzip | [Sources](workloads/atomic/zlib/REFERENCES.md) |
| [jq](SPEC/02-jq.md) | Tape parser, `name` and `compact` timed with one or four processes | All four filters checked against image-pinned jq on unsplit inputs | [Sources](workloads/atomic/jq/REFERENCES.md) |
| [http](SPEC/03-http.md) | Loopback epoll HTTP/1.1 with one or four workers | Byte oracle, slow readers, malformed requests and pipelining | [Sources](workloads/atomic/http/REFERENCES.md) |
| [btree](SPEC/04-btree.md) | Build, read, update, scan and delete 4M keys at two widths (`u64`, `key16`) | Direct-address trace replay + root collapse check | [Sources](workloads/atomic/btree/REFERENCES.md) |
| [bfs](SPEC/05-bfs.md) | RMAT-20 (1t/4t push/pull) + 720×720 planar `road-grid` (pure top-down) | FIFO traversal, full level histograms | [Sources](workloads/atomic/bfs/REFERENCES.md) |
| [raster2d](SPEC/06-raster2d.md) | Cubic paths, fill coverage and RGBA compositing across 105 real SVGs (4 suites) | Integer Bernstein reference, full RGBA frames | [Sources](workloads/atomic/raster2d/REFERENCES.md) |
| [cdcl-sat](SPEC/07-cdcl-sat.md) | Parse and solve 100 verbatim SAT Competition CNFs (`crafted-40`, `industrial-40`, `unsat-20`) | Original clauses for 80 SAT, RUP proofs for 20 UNSAT | [Sources](workloads/atomic/cdcl-sat/REFERENCES.md) |
| [mini-wasm](SPEC/08-mini-wasm.md) | Validate, lower and interpret 101 Wasm 1.0 MVP modules (`coremark`, `polybench-30`, `algorithms-45`, `systems-25`) | Binary spec assertions + Node 22 / V8 checksums & memory | [Sources](workloads/subsystems/mini-wasm/REFERENCES.md) |
| [mini-sql](SPEC/09-mini-sql.md) | Build column indexes, parse and run TPC-H SF 0.25 split (`scan-agg`, `hash-join`, `string-join`) | SQLite over the same databases and SQL text | [Sources](workloads/subsystems/mini-sql/REFERENCES.md) |
| [mini-uv](SPEC/10-mini-uv.md) | Resolve 300 roots across the crates.io, PyPI and backtracking fixtures | Independent Rust `pubgrub` crate and boundary cases | [Sources](workloads/subsystems/mini-uv/REFERENCES.md) |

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
