# Aligned Native

Source: `71551985304f1550eea324c2f84f2e7feb55f17b`. 25 measured rounds, 4125 samples. Two warmups discarded. No outlier removal.

Ratios use the median of same-round comparisons. A flagged cell shows no ratio: split = separated timings; spread = noisy pairs; drift = ratios disagree; probe = variable core speed; client = high client CPU; load = low server CPU. tail = unstable batch p99 (marks latency only, does not withhold throughput ratio); startup = process median under 5 ms. See SPEC/rules.md for thresholds. All observations are retained.

Median ± MAD in ms or requests/s; parenthesized values are speedups vs C++. p99 is the median of separately measured batch p99s (16 requests for plaintext and JSON, one for health). IQR and range are in summary.json.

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

HTTP CPU use in cores (median server / client). Server CPU includes setup and teardown and is divided by client wall time. Client CPU covers the two-second throughput window. Health uses one connection, even with four listeners.

| Case | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---:|---:|---:|---:|---:|
| http/plaintext/1w | 0.99 / 0.88 | 0.99 / 0.87 | 0.99 / 0.90 | 0.99 / 0.86 | 0.99 / 0.91 |
| http/json/1w | 0.99 / 0.82 | 0.99 / 0.87 | 0.99 / 0.89 | 0.99 / 0.86 | 0.99 / 0.89 |
| http/plaintext/4w | 3.96 / 3.04 | 3.95 / 2.96 | 3.96 / 3.04 | 3.96 / 2.95 | 3.96 / 3.06 |
| http/json/4w | 3.95 / 2.87 | 3.96 / 2.99 | 3.96 / 3.07 | 3.96 / 2.93 | 3.96 / 3.05 |

BFS: two warmups, 15 diagnostic rounds. Flags replace unstable estimates; drift includes disagreement with the scored block.

BFS diagnostic (ms, unscored). Decode includes launch and one input read. Each traversal column is the median of (eight passes − one pass) / 7 for all four roots, including per-root allocation and output. These estimates are not additive components of the scored times.

| Build | Read + decode | Extra pass 1t | Extra pass 4t |
|---|---:|---:|---:|
| blood | 187.10 | 69.86 | 24.32 |
| cpp | 177.56 | 77.43 | 26.52 |
| rust | 159.67 | 73.02 | spread |
| zig-safe | 179.17 | 78.78 | drift |
| zig-fast | 161.81 | 72.64 | 23.46 |

Build budget: CPUs 0–7; up to eight C++ compiles before the link. No DWARF debug sections in any measured executable.

Build cost and size (one release binary per configuration):

| Build | Clean s | One-file rebuild s | Stripped B | .text B |
|---|---:|---:|---:|---:|
| blood | 6.328 | 1.317 | 738816 | 627572 |
| cpp | 2.527 | 1.290 | 203816 | 178903 |
| rust | 7.383 | 5.231 | 635648 | 490415 |
| zig-safe | 19.054 | 7.627 | 411720 | 330714 |
| zig-fast | 17.195 | 5.824 | 236456 | 196553 |
