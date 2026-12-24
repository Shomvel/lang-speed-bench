# Aligned Native

Source: `8fc3e56d0574d5d8de476f74bd2f0a7b0447dd41`. 25 measured rounds, 4500 samples. Two warmups discarded. No outlier removal.

Ratios use the median of same-round comparisons. A flagged cell shows no ratio: split = separated timings; spread = noisy pairs; drift = ratios disagree; probe = variable core speed; client = high client CPU; load = low server CPU. tail = unstable batch p99; startup = process median under 5 ms. See SPEC/rules.md for thresholds. All observations are retained.

Median ± MAD in ms or requests/s; parenthesized values are speedups vs C++. p99 is the median of separately measured batch p99s (16 requests for plaintext and JSON, one for health). IQR and range are in summary.json.

| Case | Unit | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---|---:|---:|---:|---:|---:|
| zlib/silesia | ms | 1294.20 ± 3.16 (0.99×) | 1277.82 ± 4.50 (1.00×) | 1275.24 ± 3.88 (1.00×) | 1326.29 ± 2.68 (0.96×) | 1284.69 ± 3.98 (1.00×) |
| zlib/synthetic | ms | 22.41 ± 0.07 (1.02×) | 22.99 ± 0.06 (1.00×) | 23.03 ± 0.05 (1.00×) | 23.44 ± 0.04 (0.98×) | 22.64 ± 0.09 (1.02×) |
| jq/access/name/1t | ms | 30.72 ± 0.31 (1.13×) | 34.68 ± 0.57 (1.00×) | 28.86 ± 0.37 (1.21×) | 38.53 ± 0.36 (0.90×) | 29.73 ± 0.35 (1.16×) |
| jq/access/name/4t | ms | 8.54 ± 0.08 (1.17×) | 10.01 ± 0.12 (1.00×) | 8.30 ± 0.13 (1.20×) | 10.52 ± 0.15 (0.95×) | 8.44 ± 0.23 (1.19×) |
| jq/access/select/1t | ms | 36.81 ± 0.24 (1.16×) | 42.77 ± 0.33 (1.00×) | 35.54 ± 0.20 (1.21×) | 48.30 ± 0.39 (0.89×) | 38.39 ± 0.22 (1.12×) |
| jq/access/select/4t | ms | 10.28 ± 0.08 (1.20×) | 12.31 ± 0.16 (1.00×) | 10.06 ± 0.13 (1.22×) | 13.12 ± 0.18 (0.93×) | 10.63 ± 0.13 (1.15×) |
| jq/access/compact/1t | ms | 54.04 ± 0.34 (1.20×) | 64.89 ± 0.85 (1.00×) | 55.82 ± 0.29 (1.16×) | 64.68 ± 0.39 (1.00×) | 55.81 ± 0.32 (1.17×) |
| jq/access/compact/4t | ms | 14.66 ± 0.12 (1.21×) | 17.82 ± 0.15 (1.00×) | 15.23 ± 0.12 (1.17×) | 17.29 ± 0.15 (1.03×) | 15.00 ± 0.14 (1.19×) |
| jq/mixed/name/1t | ms | 4.85 ± 0.09 (startup) | 6.09 ± 0.13 (1.00×) | 4.87 ± 0.10 (startup) | 6.22 ± 0.09 (0.98×) | 4.91 ± 0.12 (startup) |
| jq/mixed/name/4t | ms | 2.00 ± 0.03 (startup) | 2.82 ± 0.03 (startup) | 2.13 ± 0.05 (startup) | 2.36 ± 0.06 (startup) | 1.95 ± 0.04 (startup) |
| jq/mixed/select/1t | ms | 5.56 ± 0.08 (1.30×) | 7.16 ± 0.09 (1.00×) | 5.61 ± 0.07 (1.27×) | 7.37 ± 0.07 (0.96×) | 5.78 ± 0.05 (1.24×) |
| jq/mixed/select/4t | ms | 2.24 ± 0.07 (startup) | 3.20 ± 0.05 (startup) | 2.40 ± 0.10 (startup) | 2.65 ± 0.04 (startup) | 2.25 ± 0.07 (startup) |
| jq/mixed/compact/1t | ms | 7.65 ± 0.09 (1.28×) | 9.83 ± 0.06 (1.00×) | 8.31 ± 0.09 (1.19×) | 9.29 ± 0.11 (1.06×) | 8.15 ± 0.09 (1.21×) |
| jq/mixed/compact/4t | ms | 2.79 ± 0.05 (startup) | 3.89 ± 0.07 (startup) | 3.11 ± 0.07 (startup) | 3.17 ± 0.04 (startup) | 2.84 ± 0.03 (startup) |
| jq/entries/compact/1t | ms | 14.30 ± 0.13 (1.20×) | 17.05 ± 0.07 (1.00×) | 14.58 ± 0.09 (1.17×) | 18.35 ± 0.17 (0.93×) | 14.23 ± 0.09 (1.20×) |
| jq/entries/entries/1t | ms | 14.27 ± 0.19 (1.18×) | 16.80 ± 0.14 (1.00×) | 14.38 ± 0.16 (1.17×) | 18.29 ± 0.20 (0.92×) | 14.11 ± 0.15 (1.19×) |
| jq/twitter/compact/1t | ms | 2.96 ± 0.03 (startup) | 4.04 ± 0.07 (startup) | 3.30 ± 0.05 (startup) | 4.54 ± 0.09 (startup) | 3.00 ± 0.06 (startup) |
| jq/citm_catalog/compact/1t | ms | 4.37 ± 0.08 (startup) | 5.52 ± 0.10 (1.00×) | 4.63 ± 0.08 (startup) | 8.92 ± 0.26 (0.62×) | 4.39 ± 0.09 (startup) |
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

HTTP CPU use in cores (median server / client). Server CPU includes setup and teardown and is divided by client wall time. Client CPU covers the two-second throughput window. Health uses one connection, even with four listeners.

| Case | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---:|---:|---:|---:|---:|
| http/plaintext/1w | 0.99 / 0.77 | 0.99 / 0.79 | 0.99 / 0.80 | 0.99 / 0.79 | 0.99 / 0.78 |
| http/json/1w | 0.99 / 0.77 | 0.99 / 0.80 | 0.99 / 0.80 | 0.99 / 0.76 | 0.99 / 0.78 |
| http/health/1w | 0.52 / 0.56 | 0.51 / 0.56 | 0.57 / 0.56 | 0.53 / 0.58 | 0.54 / 0.59 |
| http/plaintext/4w | 3.96 / 2.83 | 3.96 / 2.91 | 3.96 / 3.00 | 3.95 / 2.86 | 3.96 / 2.87 |
| http/json/4w | 3.95 / 2.77 | 3.96 / 2.86 | 3.95 / 2.92 | 3.95 / 2.79 | 3.96 / 2.82 |
| http/health/4w | 0.56 / 0.56 | 0.57 / 0.55 | 0.57 / 0.60 | 0.54 / 0.55 | 0.56 / 0.56 |

BFS: two warmups, 15 diagnostic rounds. Flags replace unstable estimates; drift includes disagreement with the scored block.

BFS diagnostic (ms, unscored). Decode includes launch and one input read. Each traversal column is the median of (eight passes − one pass) / 7 for all four roots, including per-root allocation and output. These estimates are not additive components of the scored times.

| Build | Read + decode | Extra pass 1t | Extra pass 4t |
|---|---:|---:|---:|
| blood | probe, spread | spread | drift, spread |
| cpp | spread | spread | drift, spread |
| rust | spread | probe, spread | drift, spread |
| zig-safe | spread | probe, spread | drift, spread |
| zig-fast | spread | spread | drift, spread |

Build budget: CPUs 0–7; up to eight C++ compiles before the link. No DWARF debug sections in any measured executable.

Build cost and size (one release binary per configuration):

| Build | Clean s | One-file rebuild s | Stripped B | .text B |
|---|---:|---:|---:|---:|
| blood | 3.276 | 3.279 | 678168 | 579040 |
| cpp | 2.444 | 1.233 | 185704 | 163405 |
| rust | 7.382 | 4.826 | 596920 | 463487 |
| zig-safe | 18.852 | 7.027 | 381368 | 305754 |
| zig-fast | 17.145 | 5.273 | 220280 | 185945 |
