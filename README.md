# lang-speed-bench

Compare seven languages across ten workloads on Linux x86-64-v3.
The algorithm, inputs, operations and required output are fixed. Each
language can use its own types, standard containers and control flow.
The default **Aligned Native** suite compares C++ (reference), Rust, Blood,
Zig Safe and Zig Fast. **Runtime v1** adds Go, Java, Node.js, Bun and a Bun
standalone build to that same run.

[Paired v2 report](results/20261224-linux-x86_64-v3-paired-v2/report.md) · [Raw data](results/20261224-linux-x86_64-v3-paired-v2/) · [Reproduce](#reproduce) ·
[Rules](SPEC/rules.md) · [Fairness](SPEC/fairness.md) ·
[Implementation notes](SPEC/alignment.md) · [All runs](results/README.md)

## Go, Java and JavaScript

On the [Linux benchmark host](env/README.md), build the full image from
this checkout. An older image may have only the native toolchains.

```sh
./bench image build
./bench dev mini-wasm --variants go java js js-bun js-bun-aot
./bench run --runtimes --out ./out-runtime
./bench summary ./out-runtime --git
./bench charts ./out-runtime --out ./out-runtime/charts --git
```

`js` runs Node.js, `js-bun` runs Bun directly, and `js-bun-aot` uses
`bun build --compile --bytecode`. The three share source files. Bun's
standalone executable includes precompiled bytecode and the engine;
it can still JIT at run time. File timings include a fresh process and
runtime startup on every invocation.

`--runtimes` runs all ten configurations together, with two warmups and
30 measured rounds (or `--rounds 50`). The [runtime rules](SPEC/runtimes.md)
explain which cases count in the shared summary and how to read build sizes.
The [GraalVM Native Image diagnostic](results/diagnostics/runtime-v1/#java-on-graalvm-native-image)
compares the same JAR on HotSpot and as a native executable in a separate
guest. It does not enter the ten-build comparison.
The paired-v2 results below belong to the original five configurations.

## Results · paired v2

One offline guest built [the measured revision](https://github.com/Shomvel/lang-speed-bench/tree/8fc3e56d0574d5d8de476f74bd2f0a7b0447dd41).
Every build passed **98 independent checks**, including 26 expected
rejections. For each of 36 cases the harness discarded two warmups per
build, then collected 25 rounds with balanced execution order. All
**4,500 samples**, **8,250 worker-CPU probes**, **12,288,000 latency
batches** and **375 warmed BFS diagnostic invocations** are retained.
For the previous implementation and rules, see the
[historical v1 report](results/20261224-linux-x86_64-v3-paired-v1/report.md),
[what v1 missed](SPEC/fairness.md#what-paired-v1-missed) and the
[36-case same-guest A/B comparison](results/diagnostics/paired-v2/) (whose
five candidate executables match this scored run byte-for-byte).

Read each cell as **median ± median absolute deviation (MAD)**. A ratio
above 1 favors the candidate. We take the median of same-round ratios:
C++ time / candidate time for file commands, candidate rate / C++ rate
for HTTP. The ratio can differ from
dividing the displayed medians. HTTP p99 is the median of 25 separately
measured batch p99s (16 requests for plaintext and JSON, one for health).

The [paired-v2 rules](SPEC/rules.md#paired-comparisons-paired-v2)
withheld **67 of 144** comparisons against C++ (32 `split`, 26 `startup`,
24 `tail`, 24 `probe`, 12 `spread`, 2 `drift`; flags can overlap; 15
reference cells also show flags). A flag replaces the ratio but leaves the
measurements visible. `split` marks separated observations, `spread`
variable pairs, `drift` disagreement with the ratio of medians, `probe`
variable core speed on any worker CPU, `tail` unstable HTTP batch p99,
`startup` a file median under 5 ms, and `client` / `load` high client or
low server CPU. The probes do not measure clock frequency directly. See
[what was withheld](results/README.md#what-was-withheld-paired-v2) and
[sensitivity to round order](results/README.md#sensitivity-to-round-order-paired-v2).

### Balanced 10-workload view

![Speed relative to C++ across 10 workloads](charts/speed.svg)

Run `./bench summary` (or `./bench charts` to regenerate the SVGs) to
reproduce these numbers. Each workload receives equal weight (geometric mean
of unflagged speedups vs C++ `1.00×`; `s/t` shows scored vs total cases in
that workload):

| Workload | Cases | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---:|---:|---:|---:|---:|---:|
| zlib | 2 | 1.01× | 1.00× | 1.00× | 0.97× | 1.01× |
| jq | 17 | 1.20× (11/17) | 1.00× (13/17) | 1.20× (11/17) | 0.92× (13/17) | 1.19× (11/17) |
| http | 6 | withheld | withheld | withheld | withheld | withheld |
| btree | 2 | withheld | withheld | withheld | withheld | withheld |
| bfs | 2 | 1.11× (1/2) | 1.00× (1/2) | withheld | 1.00× (1/2) | 1.05× (1/2) |
| raster2d | 1 | 0.76× | 1.00× | 0.89× | 0.75× | 0.99× |
| cdcl-sat | 3 | 0.96× (1/3) | 1.00× (1/3) | 0.94× (1/3) | 0.93× (1/3) | 0.99× (1/3) |
| mini-wasm | 1 | 0.74× | 1.00× | 0.86× | 0.82× | 0.89× |
| mini-sql | 1 | 0.84× | 1.00× | 0.89× | 0.82× | 0.93× |
| mini-uv | 1 | 1.09× | 1.00× | 1.11× | 1.01× | 1.09× |

### Per-case measurements

To avoid overweighting JSON (17 of 36 cases, including 6 sub-5 ms `startup`
rows), the main table shows four representative `jq` cases; all 17 JSON rows
remain below and in the [full report](results/20261224-linux-x86_64-v3-paired-v2/report.md).

| Case | Unit | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---|---:|---:|---:|---:|---:|
| zlib/silesia | ms | 1294.20 ± 3.16 (0.99×) | 1277.82 ± 4.50 (1.00×) | 1275.24 ± 3.88 (1.00×) | 1326.29 ± 2.68 (0.96×) | 1284.69 ± 3.98 (1.00×) |
| zlib/synthetic | ms | 22.41 ± 0.07 (1.02×) | 22.99 ± 0.06 (1.00×) | 23.03 ± 0.05 (1.00×) | 23.44 ± 0.04 (0.98×) | 22.64 ± 0.09 (1.02×) |
| jq/access/select/1t | ms | 36.81 ± 0.24 (1.16×) | 42.77 ± 0.33 (1.00×) | 35.54 ± 0.20 (1.21×) | 48.30 ± 0.39 (0.89×) | 38.39 ± 0.22 (1.12×) |
| jq/access/compact/4t | ms | 14.66 ± 0.12 (1.21×) | 17.82 ± 0.15 (1.00×) | 15.23 ± 0.12 (1.17×) | 17.29 ± 0.15 (1.03×) | 15.00 ± 0.14 (1.19×) |
| jq/entries/entries/1t | ms | 14.27 ± 0.19 (1.18×) | 16.80 ± 0.14 (1.00×) | 14.38 ± 0.16 (1.17×) | 18.29 ± 0.20 (0.92×) | 14.11 ± 0.15 (1.19×) |
| jq/canada/compact/1t | ms | 7.93 ± 0.14 (1.22×) | 9.67 ± 0.05 (1.00×) | 7.79 ± 0.09 (1.24×) | 11.75 ± 0.35 (0.83×) | 7.80 ± 0.15 (1.25×) |
| http/plaintext/1w | req/s | 1595824.00 ± 19360.00 (tail), p99 734.7 µs | 1642016.00 ± 19312.00 (tail), p99 718.8 µs | 1703472.00 ± 24080.00 (tail), p99 707.0 µs | 1623616.00 ± 14080.00 (tail), p99 687.3 µs | 1598512.00 ± 20128.00 (tail), p99 731.1 µs |
| http/json/1w | req/s | 1558224.00 ± 62672.00 (tail), p99 809.2 µs | 1620096.00 ± 45184.00 (tail), p99 754.0 µs | 1652560.00 ± 57376.00 (tail), p99 732.7 µs | 1562112.00 ± 63824.00 (tail), p99 743.8 µs | 1569376.00 ± 53504.00 (tail), p99 790.2 µs |
| http/health/1w | req/s | 35402.00 ± 3819.00 (split, probe, tail), p99 37.5 µs | 35944.00 ± 2660.00 (split, probe, tail), p99 35.7 µs | 36233.00 ± 2692.50 (split, probe, tail), p99 35.9 µs | 36240.00 ± 3693.50 (split, probe, tail), p99 36.0 µs | 35829.00 ± 2246.50 (split, probe, tail), p99 35.7 µs |
| http/plaintext/4w | req/s | 6067600.00 ± 323712.00 (tail), p99 435.4 µs | 6400832.00 ± 361104.00 (tail), p99 397.7 µs | 6587120.00 ± 296992.00 (tail), p99 421.0 µs | 6199408.00 ± 383040.00 (tail), p99 432.6 µs | 6198064.00 ± 337984.00 (tail), p99 449.2 µs |
| http/json/4w | req/s | 5592160.00 ± 510000.00 (split, probe, tail), p99 469.7 µs | 5781392.00 ± 579216.00 (split, probe, tail), p99 511.2 µs | 6085280.00 ± 411600.00 (split, probe, tail), p99 445.9 µs | 5698480.00 ± 481216.00 (split, probe, tail), p99 536.7 µs | 5497888.00 ± 569856.00 (split, probe, tail), p99 528.5 µs |
| http/health/4w | req/s | 37173.50 ± 10146.50 (split, probe, tail), p99 34.0 µs | 36931.50 ± 8768.00 (split, probe, tail), p99 35.0 µs | 47560.50 ± 7777.00 (split, drift, probe, tail), p99 34.7 µs | 36025.00 ± 4753.50 (split, spread, probe, tail), p99 35.3 µs | 36749.00 ± 5683.00 (split, probe, tail), p99 30.9 µs |
| btree/ycsb10m-u64 | ms | 8958.51 ± 792.53 (split, spread, probe) | 6974.17 ± 471.13 (split, probe) | 8982.64 ± 1043.54 (split, probe) | 8146.46 ± 1148.54 (split, spread, probe) | 7297.04 ± 816.74 (split, spread, probe) |
| btree/ycsb10m-key16 | ms | 15493.57 ± 3616.16 (split, spread, probe) | 13864.22 ± 2528.65 (split, probe) | 15401.01 ± 2207.71 (split, spread, probe) | 13889.27 ± 1443.89 (split, spread, probe) | 14918.37 ± 1973.33 (split, spread, drift, probe) |
| bfs/rmat20-1t | ms | 479.33 ± 17.71 (1.11×) | 528.63 ± 11.21 (1.00×) | 487.59 ± 18.17 (spread) | 536.71 ± 20.60 (1.00×) | 497.01 ± 18.58 (1.05×) |
| bfs/rmat20-4t | ms | 279.47 ± 41.83 (split, probe) | 283.69 ± 34.50 (split, probe) | 279.09 ± 35.61 (split, spread, probe) | 300.50 ± 31.87 (split, spread, probe) | 276.87 ± 40.56 (split, spread, probe) |
| raster2d/tiger | ms | 28.98 ± 0.35 (0.76×) | 22.18 ± 0.31 (1.00×) | 24.69 ± 0.20 (0.89×) | 29.98 ± 0.47 (0.75×) | 22.44 ± 0.18 (0.99×) |
| cdcl-sat/3col120_5_2 | ms | 238.77 ± 1.89 (0.96×) | 227.70 ± 1.75 (1.00×) | 242.99 ± 3.04 (0.94×) | 245.14 ± 1.68 (0.93×) | 230.75 ± 1.12 (0.99×) |
| cdcl-sat/3col160_5_6 | ms | 126.37 ± 4.11 (split) | 119.03 ± 2.55 (split) | 128.05 ± 3.70 (split) | 130.42 ± 5.83 (split) | 122.13 ± 4.55 (split) |
| cdcl-sat/3col60_5_9 | ms | 3.20 ± 0.17 (split, startup) | 3.85 ± 0.22 (split, startup) | 3.54 ± 0.36 (split, startup) | 3.27 ± 0.19 (split, startup) | 3.05 ± 0.16 (split, startup) |
| mini-wasm/coremark | ms | 100.90 ± 0.66 (0.74×) | 75.01 ± 0.60 (1.00×) | 87.47 ± 0.93 (0.86×) | 92.12 ± 1.59 (0.82×) | 84.46 ± 1.76 (0.89×) |
| mini-sql/tpch | ms | 111.38 ± 1.91 (0.84×) | 92.54 ± 1.62 (1.00×) | 104.99 ± 2.82 (0.89×) | 114.05 ± 1.84 (0.82×) | 99.13 ± 2.11 (0.93×) |
| mini-uv/crates-10k | ms | 61.99 ± 0.50 (1.09×) | 67.76 ± 0.52 (1.00×) | 61.31 ± 0.93 (1.11×) | 67.25 ± 0.96 (1.01×) | 62.04 ± 0.63 (1.09×) |

<details>
<summary>Remaining 13 JSON (`jq`) cases (including 6 sub-5 ms `startup`-withheld rows)</summary>

| Case | Unit | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---|---:|---:|---:|---:|---:|
| jq/access/name/1t | ms | 30.72 ± 0.31 (1.13×) | 34.68 ± 0.57 (1.00×) | 28.86 ± 0.37 (1.21×) | 38.53 ± 0.36 (0.90×) | 29.73 ± 0.35 (1.16×) |
| jq/access/name/4t | ms | 8.54 ± 0.08 (1.17×) | 10.01 ± 0.12 (1.00×) | 8.30 ± 0.13 (1.20×) | 10.52 ± 0.15 (0.95×) | 8.44 ± 0.23 (1.19×) |
| jq/access/select/4t | ms | 10.28 ± 0.08 (1.20×) | 12.31 ± 0.16 (1.00×) | 10.06 ± 0.13 (1.22×) | 13.12 ± 0.18 (0.93×) | 10.63 ± 0.13 (1.15×) |
| jq/access/compact/1t | ms | 54.04 ± 0.34 (1.20×) | 64.89 ± 0.85 (1.00×) | 55.82 ± 0.29 (1.16×) | 64.68 ± 0.39 (1.00×) | 55.81 ± 0.32 (1.17×) |
| jq/mixed/name/1t | ms | 4.85 ± 0.09 (startup) | 6.09 ± 0.13 (1.00×) | 4.87 ± 0.10 (startup) | 6.22 ± 0.09 (0.98×) | 4.91 ± 0.12 (startup) |
| jq/mixed/name/4t | ms | 2.00 ± 0.03 (startup) | 2.82 ± 0.03 (startup) | 2.13 ± 0.05 (startup) | 2.36 ± 0.06 (startup) | 1.95 ± 0.04 (startup) |
| jq/mixed/select/1t | ms | 5.56 ± 0.08 (1.30×) | 7.16 ± 0.09 (1.00×) | 5.61 ± 0.07 (1.27×) | 7.37 ± 0.07 (0.96×) | 5.78 ± 0.05 (1.24×) |
| jq/mixed/select/4t | ms | 2.24 ± 0.07 (startup) | 3.20 ± 0.05 (startup) | 2.40 ± 0.10 (startup) | 2.65 ± 0.04 (startup) | 2.25 ± 0.07 (startup) |
| jq/mixed/compact/1t | ms | 7.65 ± 0.09 (1.28×) | 9.83 ± 0.06 (1.00×) | 8.31 ± 0.09 (1.19×) | 9.29 ± 0.11 (1.06×) | 8.15 ± 0.09 (1.21×) |
| jq/mixed/compact/4t | ms | 2.79 ± 0.05 (startup) | 3.89 ± 0.07 (startup) | 3.11 ± 0.07 (startup) | 3.17 ± 0.04 (startup) | 2.84 ± 0.03 (startup) |
| jq/entries/compact/1t | ms | 14.30 ± 0.13 (1.20×) | 17.05 ± 0.07 (1.00×) | 14.58 ± 0.09 (1.17×) | 18.35 ± 0.17 (0.93×) | 14.23 ± 0.09 (1.20×) |
| jq/twitter/compact/1t | ms | 2.96 ± 0.03 (startup) | 4.04 ± 0.07 (startup) | 3.30 ± 0.05 (startup) | 4.54 ± 0.09 (startup) | 3.00 ± 0.06 (startup) |
| jq/citm_catalog/compact/1t | ms | 4.37 ± 0.08 (startup) | 5.52 ± 0.10 (1.00×) | 4.63 ± 0.08 (startup) | 8.92 ± 0.26 (0.62×) | 4.39 ± 0.09 (startup) |

</details>

## Diagnostics

### HTTP load

For four-worker plaintext and JSON, median client use ranged from
2.77–3.00 cores and median server use from 3.95–3.96.
All ten build/route combinations met both CPU criteria. Nevertheless,
batch `p99_us` exceeded the `tail` limit on every route, withholding all
24 HTTP comparisons (12 comparisons on `plaintext/1w`, `json/1w` and
`plaintext/4w` by `tail` alone; `json/4w` and both `health` routes also
triggered `split` and `probe`). See
[the breakdown by route](results/README.md#what-was-withheld-paired-v2).

[Client calibration](results/diagnostics/http/) selected four client
threads (pinned one per CPU across CPUs 4–7 in v2), 64 connections and a
32-request throughput burst. The server still buffers at most 16 replies.
Each connection drains and checks one final burst outside the rate, and
each latency run warms every connection with 32 verified batches before
recording 16,384 measured batches. [Historical wrk measurements](results/20261224-linux-x86_64-v3/report.md)
used a different load.

HTTP CPU use in cores (median server / client). Server CPU includes setup and teardown and is divided by client wall time. Client CPU covers the two-second throughput window. Health uses one connection, even with four listeners.

| Case | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---:|---:|---:|---:|---:|
| http/plaintext/1w | 0.99 / 0.77 | 0.99 / 0.79 | 0.99 / 0.80 | 0.99 / 0.79 | 0.99 / 0.78 |
| http/json/1w | 0.99 / 0.77 | 0.99 / 0.80 | 0.99 / 0.80 | 0.99 / 0.76 | 0.99 / 0.78 |
| http/health/1w | 0.52 / 0.56 | 0.51 / 0.56 | 0.57 / 0.56 | 0.53 / 0.58 | 0.54 / 0.59 |
| http/plaintext/4w | 3.96 / 2.83 | 3.96 / 2.91 | 3.96 / 3.00 | 3.95 / 2.86 | 3.96 / 2.87 |
| http/json/4w | 3.95 / 2.77 | 3.96 / 2.86 | 3.95 / 2.92 | 3.95 / 2.79 | 3.96 / 2.82 |
| http/health/4w | 0.56 / 0.56 | 0.57 / 0.55 | 0.57 / 0.60 | 0.54 / 0.55 | 0.56 / 0.56 |

### BFS traversal

The [thread traces](results/diagnostics/bfs/) show that the four-lane
implementations reuse their helpers. Blood also starts a runtime rescue
thread within the same four-CPU budget. A separate
[C++ BFS allocation experiment](results/diagnostics/paired-v2/bfs/)
locates recurrent minor faults in per-level vector growth.

In paired v2 the unscored block runs next to the scored BFS block with
two warmups and 15 diagnostic rounds (375 invocations, 825 CPU probes).
All 15 estimates triggered a preset flag (15 `spread`, 5 `drift`, 3
`probe`), so the table reports flags instead of point estimates. Decode
medians stayed well below the scored 1t medians (282.63–312.27 ms vs
479.33–536.71 ms), while the diagnostic 4t medians ran slower than the
scored 4t medians (`drift`). See
[BFS measurement blocks](results/README.md#bfs-measurement-blocks-paired-v2).

BFS diagnostic (ms, unscored). Decode includes launch and one input read. Each traversal column is the median of (eight passes − one pass) / 7 for all four roots, including per-root allocation and output. These estimates are not additive components of the scored times.

| Build | Read + decode | Extra pass 1t | Extra pass 4t |
|---|---:|---:|---:|
| blood | probe, spread | spread | drift, spread |
| cpp | spread | spread | drift, spread |
| rust | spread | probe, spread | drift, spread |
| zig-safe | spread | probe, spread | drift, spread |
| zig-fast | spread | spread | drift, spread |

### Build cost and size

![Build speed and binary size](charts/builds.svg)

Build budget: CPUs 0–7; up to eight C++ compiles before the link. No DWARF debug sections in any measured executable.

One release binary per configuration:

| Build | Clean s | One-file rebuild s | Stripped B | .text B |
|---|---:|---:|---:|---:|
| blood | 3.276 | 3.279 | 678168 | 579040 |
| cpp | 2.444 | 1.233 | 185704 | 163405 |
| rust | 7.382 | 4.826 | 596920 | 463487 |
| zig-safe | 18.852 | 7.027 | 381368 | 305754 |
| zig-fast | 17.145 | 5.273 | 220280 | 185945 |

### Peak memory overview

![Median peak memory (RSS, MiB)](charts/memory.svg)

## Execution and limits

The guest reported AMD EPYC, Ubuntu 24.04.5 LTS, Linux 6.18.59,
8 virtual CPUs and 16 GiB of provisioned memory. The [tool lock](env/tools.lock.json)
pins Clang/LLD 21.1.8, Rust 1.94.1 (LLVM 21.1.8), Zig 0.14.1 and Blood
0.0.21. The [collection record](results/20261224-linux-x86_64-v3-paired-v2/collection.json)
ties the returned files to the uploaded revision.

- Serial file commands use CPU 2. Four-process NDJSON, four-lane BFS
  and four-worker HTTP use CPUs 0–3. Clients use 4–7. File times include
  launch, input, computation, output and exit. Startup can dominate short
  commands, and paired v2 withholds ratios when either file median is
  under 5 ms. HTTP throughput excludes server launch.
- [Raw samples](results/20261224-linux-x86_64-v3-paired-v2/samples.jsonl) record CPU time, faults, context
  switches, per-CPU probes and worker peaks. A sum of peaks need not occur
  at one instant. The [summary](results/20261224-linux-x86_64-v3-paired-v2/summary.json)
  includes IQR, range and both ratio estimators. Repeated rounds on one
  guest are not independent host runs.
- [Environment and build records](results/20261224-linux-x86_64-v3-paired-v2/env.json) contain commands,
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
./bench verify     # Replay & verify the published paired-v2 receipt (< 1s, no compiler)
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
./bench reproduce --pull results/20261224-linux-x86_64-v3-paired-v2 ./out
# Or build both Docker layers from Git history instead of pulling GHCR:
./bench reproduce results/20261224-linux-x86_64-v3-paired-v2 ./out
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
`--workloads ...`. When `LANGBENCH_RUNTIMES=1`, use the full image and add
`--runtimes` to that command. Copy the four receipts and SHA256SUMS from `out/`, check
the guest command status and hashes, destroy the instance even on error, and
return nonzero if any step fails. The launcher replays the summary and report
from the returned samples and verifies all five file roles.

Language adapters live in [harness/plugins](harness/plugins/). A plugin exposes
a variant-to-safety mapping and a build plan, and supplies a driver implementing
`EXE WORKLOAD MODE FILE [FILE ...]`. Each new language provides its own sources
beside the others. The paired-v2 contract covers the five configurations
listed in the [rules](SPEC/rules.md). A new contender needs a corresponding
build plan, safety and dependency checks and a balanced schedule.
