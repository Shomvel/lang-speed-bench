# Aligned Native

Source: `2e12c630612647814259f7d31ea9758958f1dd55`. 25 measured rounds, 4500 samples. Two warmups discarded. No outlier removal.

Ratios use the median of same-round comparisons. A flagged cell shows no ratio: split = separated timings; spread = noisy pairs; drift = ratios disagree; probe = variable core speed; client = high client CPU; load = low server CPU. tail = unstable batch p99; startup = process median under 5 ms. See SPEC/rules.md for thresholds. All observations are retained.

Median ± MAD in ms or requests/s; parenthesized values are speedups vs C++. p99 is the median of separately measured batch p99s (16 requests for plaintext and JSON, one for health). IQR and range are in summary.json.

| Case | Unit | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---|---:|---:|---:|---:|---:|
| zlib/silesia | ms | 1335.66 ± 14.54 (0.98×) | 1316.24 ± 16.27 (1.00×) | 1363.63 ± 21.86 (0.97×) | 1378.50 ± 15.44 (0.95×) | 1323.05 ± 17.57 (1.00×) |
| zlib/synthetic | ms | 22.90 ± 0.26 (1.02×) | 23.39 ± 0.21 (1.00×) | 24.04 ± 0.20 (0.98×) | 23.83 ± 0.14 (0.98×) | 23.10 ± 0.21 (1.01×) |
| jq/access/name/1t | ms | 30.03 ± 0.17 (1.03×) | 31.08 ± 0.20 (1.00×) | 28.21 ± 0.13 (1.10×) | 37.78 ± 0.52 (0.83×) | 29.43 ± 0.22 (1.06×) |
| jq/access/name/4t | ms | 8.48 ± 0.07 (1.08×) | 9.20 ± 0.11 (1.00×) | 8.29 ± 0.17 (split) | 10.67 ± 0.09 (0.86×) | 8.27 ± 0.09 (1.11×) |
| jq/access/select/1t | ms | 36.21 ± 0.24 (1.07×) | 38.64 ± 0.25 (1.00×) | 34.61 ± 0.18 (1.12×) | 47.91 ± 0.54 (0.81×) | 37.85 ± 0.30 (1.02×) |
| jq/access/select/4t | ms | 9.90 ± 0.11 (1.10×) | 10.87 ± 0.08 (1.00×) | 9.80 ± 0.27 (1.11×) | 12.69 ± 0.12 (0.85×) | 10.28 ± 0.11 (1.06×) |
| jq/access/compact/1t | ms | 53.53 ± 0.46 (1.08×) | 57.66 ± 0.30 (1.00×) | 54.80 ± 0.19 (1.05×) | 64.05 ± 0.61 (0.90×) | 55.50 ± 0.97 (1.04×) |
| jq/access/compact/4t | ms | 14.27 ± 0.15 (1.10×) | 15.64 ± 0.21 (1.00×) | 14.73 ± 0.14 (1.06×) | 16.91 ± 0.20 (0.93×) | 14.62 ± 0.18 (1.07×) |
| jq/mixed/name/1t | ms | 4.66 ± 0.06 (startup) | 5.21 ± 0.06 (1.00×) | 4.60 ± 0.05 (startup) | 5.98 ± 0.05 (0.87×) | 4.64 ± 0.04 (startup) |
| jq/mixed/name/4t | ms | 1.83 ± 0.04 (startup) | 2.33 ± 0.06 (startup) | 1.92 ± 0.04 (startup) | 2.19 ± 0.08 (startup) | 1.79 ± 0.04 (startup) |
| jq/mixed/select/1t | ms | 5.39 ± 0.07 (1.21×) | 6.48 ± 0.10 (1.00×) | 5.34 ± 0.06 (1.22×) | 7.20 ± 0.04 (0.90×) | 5.64 ± 0.04 (1.15×) |
| jq/mixed/select/4t | ms | 1.98 ± 0.05 (startup) | 2.66 ± 0.07 (startup) | 2.13 ± 0.07 (startup) | 2.41 ± 0.04 (startup) | 2.02 ± 0.04 (startup) |
| jq/mixed/compact/1t | ms | 7.56 ± 0.06 (1.17×) | 8.86 ± 0.07 (1.00×) | 8.09 ± 0.06 (1.09×) | 9.19 ± 0.06 (0.97×) | 8.00 ± 0.04 (1.10×) |
| jq/mixed/compact/4t | ms | 2.60 ± 0.10 (split, startup) | 3.33 ± 0.14 (split, startup) | 2.93 ± 0.17 (split, startup) | 3.06 ± 0.12 (split, startup) | 2.67 ± 0.08 (split, startup) |
| jq/entries/compact/1t | ms | 13.82 ± 0.15 (1.08×) | 14.93 ± 0.10 (1.00×) | 13.91 ± 0.08 (1.07×) | 17.72 ± 0.16 (0.85×) | 13.63 ± 0.06 (1.09×) |
| jq/entries/entries/1t | ms | 13.64 ± 0.15 (1.09×) | 14.92 ± 0.12 (1.00×) | 13.84 ± 0.23 (1.08×) | 17.71 ± 0.13 (0.84×) | 13.65 ± 0.22 (1.09×) |
| jq/twitter/compact/1t | ms | 2.84 ± 0.03 (startup) | 3.66 ± 0.03 (startup) | 3.19 ± 0.05 (startup) | 4.49 ± 0.09 (startup) | 2.92 ± 0.02 (startup) |
| jq/citm_catalog/compact/1t | ms | 4.22 ± 0.02 (startup) | 4.96 ± 0.04 (startup) | 4.51 ± 0.05 (startup) | 8.64 ± 0.26 (startup) | 4.30 ± 0.05 (startup) |
| jq/canada/compact/1t | ms | 7.78 ± 0.07 (1.12×) | 8.66 ± 0.13 (1.00×) | 7.77 ± 0.06 (1.11×) | 11.59 ± 0.40 (0.75×) | 7.56 ± 0.07 (1.16×) |
| http/plaintext/1w | req/s | 1545920.00 ± 74944.00 (tail), p99 797.3 µs | 1615088.00 ± 50496.00 (tail), p99 778.7 µs | 1597456.00 ± 49552.00 (tail), p99 783.8 µs | 1560192.00 ± 49136.00 (tail), p99 832.4 µs | 1531776.00 ± 59888.00 (tail), p99 793.5 µs |
| http/json/1w | req/s | 1492496.00 ± 46128.00 (tail), p99 883.1 µs | 1575008.00 ± 49712.00 (tail), p99 845.6 µs | 1581952.00 ± 47568.00 (tail), p99 857.8 µs | 1521664.00 ± 73520.00 (tail), p99 814.7 µs | 1522112.00 ± 54480.00 (tail), p99 858.1 µs |
| http/health/1w | req/s | 49134.50 ± 5661.50 (split, drift, tail), p99 34.7 µs | 36730.00 ± 1130.50 (split, tail), p99 32.9 µs | 36837.50 ± 6844.50 (split, tail), p99 34.6 µs | 38026.00 ± 2003.50 (split, tail), p99 34.7 µs | 36452.00 ± 572.00 (split, tail), p99 34.7 µs |
| http/plaintext/4w | req/s | 6238048.00 ± 128384.00 (tail), p99 416.5 µs | 6610992.00 ± 136752.00 (tail), p99 386.7 µs | 6652016.00 ± 91168.00 (tail), p99 401.8 µs | 6388960.00 ± 137520.00 (tail), p99 386.2 µs | 6324528.00 ± 134832.00 (tail), p99 416.4 µs |
| http/json/4w | req/s | 6308912.00 ± 99104.00 (tail), p99 420.1 µs | 6569232.00 ± 144128.00 (tail), p99 389.7 µs | 6611040.00 ± 108592.00 (tail), p99 416.5 µs | 6320368.00 ± 78224.00 (tail), p99 414.9 µs | 6367200.00 ± 120192.00 (tail), p99 446.0 µs |
| http/health/4w | req/s | 36099.00 ± 1582.00 (split, tail), p99 34.7 µs | 36560.00 ± 1754.00 (split, tail), p99 34.9 µs | 36751.50 ± 1432.00 (split, tail), p99 34.7 µs | 36440.00 ± 1658.00 (split, spread, tail), p99 35.1 µs | 36445.00 ± 1540.00 (split, tail), p99 34.7 µs |
| btree/ycsb10m-u64 | ms | 9095.17 ± 918.28 (probe) | 6665.90 ± 403.73 (probe) | 8684.99 ± 831.06 (probe) | 7620.09 ± 733.11 (probe) | 7070.09 ± 662.75 (probe) |
| btree/ycsb10m-key16 | ms | 11770.17 ± 1966.39 (split, probe) | 9722.34 ± 1563.44 (split, probe) | 10743.10 ± 1597.99 (split, probe) | 10310.10 ± 1999.84 (split, probe) | 9683.62 ± 1692.21 (split, spread, probe) |
| bfs/rmat20-1t | ms | 292.08 ± 5.68 (1.00×) | 291.42 ± 5.64 (1.00×) | 305.82 ± 4.22 (0.95×) | 346.89 ± 9.72 (0.85×) | 313.64 ± 5.92 (0.94×) |
| bfs/rmat20-4t | ms | 247.89 ± 11.01 (0.99×) | 244.01 ± 8.61 (1.00×) | 252.00 ± 9.75 (0.98×) | 292.77 ± 16.33 (spread) | 249.93 ± 5.60 (0.98×) |
| raster2d/tiger | ms | 26.62 ± 0.12 (0.76×) | 20.28 ± 0.13 (1.00×) | 22.91 ± 0.06 (0.88×) | 27.63 ± 0.17 (0.73×) | 21.03 ± 0.05 (0.96×) |
| cdcl-sat/3col120_5_2 | ms | 222.30 ± 0.80 (0.96×) | 213.33 ± 0.51 (1.00×) | 223.61 ± 1.05 (0.95×) | 228.24 ± 1.22 (0.94×) | 214.96 ± 0.75 (0.99×) |
| cdcl-sat/3col160_5_6 | ms | 113.91 ± 0.34 (0.96×) | 109.79 ± 0.24 (1.00×) | 116.27 ± 0.67 (0.94×) | 117.77 ± 0.62 (0.93×) | 110.44 ± 0.30 (0.99×) |
| cdcl-sat/3col60_5_9 | ms | 2.65 ± 0.03 (startup) | 3.14 ± 0.02 (startup) | 2.80 ± 0.04 (startup) | 2.65 ± 0.02 (startup) | 2.51 ± 0.02 (startup) |
| mini-wasm/coremark | ms | 67.77 ± 1.49 (split) | 52.39 ± 1.41 (split) | 49.12 ± 1.05 (split) | 53.37 ± 1.37 (split) | 54.01 ± 0.79 (split) |
| mini-sql/tpch | ms | 166.17 ± 9.47 (split) | 127.89 ± 4.61 (split) | 154.38 ± 6.21 (split) | 166.47 ± 7.97 (split) | 141.55 ± 9.96 (split) |
| mini-uv/crates-10k | ms | 63.17 ± 1.22 (1.02×) | 63.93 ± 0.77 (1.00×) | 60.83 ± 1.26 (1.05×) | 68.39 ± 1.04 (0.94×) | 63.54 ± 0.84 (1.01×) |

HTTP CPU use in cores (median server / client). Server CPU includes setup and teardown and is divided by client wall time. Client CPU covers the two-second throughput window. Health uses one connection, even with four listeners.

| Case | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---:|---:|---:|---:|---:|
| http/plaintext/1w | 0.99 / 0.80 | 0.99 / 0.82 | 0.99 / 0.84 | 0.99 / 0.81 | 0.99 / 0.80 |
| http/json/1w | 0.99 / 0.77 | 0.99 / 0.80 | 0.99 / 0.80 | 0.99 / 0.77 | 0.99 / 0.77 |
| http/health/1w | 0.57 / 0.57 | 0.52 / 0.55 | 0.53 / 0.55 | 0.52 / 0.55 | 0.52 / 0.55 |
| http/plaintext/4w | 3.96 / 2.84 | 3.95 / 2.99 | 3.96 / 2.99 | 3.96 / 2.91 | 3.95 / 2.87 |
| http/json/4w | 3.96 / 2.80 | 3.95 / 2.92 | 3.96 / 2.94 | 3.96 / 2.83 | 3.96 / 2.84 |
| http/health/4w | 0.53 / 0.54 | 0.52 / 0.54 | 0.52 / 0.55 | 0.52 / 0.54 | 0.52 / 0.54 |

BFS: two warmups, 15 diagnostic rounds. Flags replace unstable estimates; drift includes disagreement with the scored block.

BFS diagnostic (ms, unscored). Decode includes launch and one input read. Each traversal column is the median of (eight passes − one pass) / 7 for all four roots, including per-root allocation and output. These estimates are not additive components of the scored times.

| Build | Read + decode | Extra pass 1t | Extra pass 4t |
|---|---:|---:|---:|
| blood | spread | drift | spread |
| cpp | spread | drift | spread |
| rust | spread | drift | spread |
| zig-safe | spread | drift | spread |
| zig-fast | spread | drift, spread | spread |

Build budget: CPUs 0–7; up to eight C++ compiles before the link. No DWARF debug sections in any measured executable.

Build cost and size (one release binary per configuration):

| Build | Clean s | One-file rebuild s | Stripped B | .text B |
|---|---:|---:|---:|---:|
| blood | 3.275 | 3.178 | 678256 | 579040 |
| cpp | 2.612 | 1.283 | 185800 | 163514 |
| rust | 7.532 | 5.026 | 596952 | 463519 |
| zig-safe | 19.262 | 7.583 | 381368 | 305754 |
| zig-fast | 18.350 | 5.676 | 220280 | 185945 |
