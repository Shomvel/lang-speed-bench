# Aligned Native

Source: `d89f5ced65896f945ddbefd5c0030bb067f42cb1`. 25 measured rounds, 4125 samples. Two warmups discarded. No outlier removal.

Ratios use the median of same-round comparisons. A flagged cell shows no ratio: split = separated timings; spread = noisy pairs; drift = ratios disagree; probe = variable core speed; client = high client CPU; load = low server CPU. tail = unstable batch p99 (marks latency only, does not withhold throughput ratio); startup = process median under 5 ms. See SPEC/rules.md for thresholds. All observations are retained.

Median ± MAD in ms or requests/s; parenthesized values are speedups vs C++. p99 is the median of separately measured batch p99s (16 requests for plaintext and JSON, one for health). IQR and range are in summary.json.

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

HTTP CPU use in cores (median server / client). Server CPU includes setup and teardown and is divided by client wall time. Client CPU covers the two-second throughput window. Health uses one connection, even with four listeners.

| Case | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---:|---:|---:|---:|---:|
| http/plaintext/1w | 0.99 / 0.91 | 0.99 / 0.88 | 0.99 / 0.93 | 0.99 / 0.89 | 0.99 / 0.93 |
| http/json/1w | 0.99 / 0.85 | 0.99 / 0.90 | 0.99 / 0.93 | 0.99 / 0.86 | 0.99 / 0.91 |
| http/plaintext/4w | 3.95 / 3.06 | 3.96 / 2.98 | 3.96 / 3.12 | 3.95 / 2.99 | 3.95 / 3.08 |
| http/json/4w | 3.95 / 2.92 | 3.96 / 3.05 | 3.96 / 3.16 | 3.96 / 2.98 | 3.96 / 3.10 |

BFS: two warmups, 15 diagnostic rounds. Flags replace unstable estimates; drift includes disagreement with the scored block.

BFS diagnostic (ms, unscored). Decode includes launch and one input read. Each traversal column is the median of (eight passes − one pass) / 7 for all four roots, including per-root allocation and output. These estimates are not additive components of the scored times.

| Build | Read + decode | Extra pass 1t | Extra pass 4t |
|---|---:|---:|---:|
| blood | 162.43 | 67.99 | spread |
| cpp | 177.70 | 76.39 | 37.30 |
| rust | 161.36 | 74.49 | spread |
| zig-safe | 174.55 | 77.39 | 39.66 |
| zig-fast | 163.43 | 72.51 | 35.92 |

Build budget: CPUs 0–7; up to eight C++ compiles before the link. No DWARF debug sections in any measured executable.

Build cost and size (one release binary per configuration):

| Build | Clean s | One-file rebuild s | Stripped B | .text B |
|---|---:|---:|---:|---:|
| blood | 6.036 | 1.216 | 737664 | 626484 |
| cpp | 2.472 | 1.282 | 204312 | 179399 |
| rust | 7.180 | 4.772 | 633920 | 489423 |
| zig-safe | 19.099 | 7.476 | 411720 | 330714 |
| zig-fast | 17.242 | 5.724 | 236456 | 196553 |
