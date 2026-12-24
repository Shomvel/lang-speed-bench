# Aligned Native

Source: `9392ed57c2b3a84aa598d6645c5c85a3c6866cea`. 15 measured rounds, 225 samples. Two warmups discarded. No outlier removal.

Median ± MAD in ms or requests/s; parenthesized values are speedups vs C++. HTTP cells also include median p99 latency. IQR and range are in summary.json.

| Case | Unit | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---|---:|---:|---:|---:|---:|
| mini-wasm/coremark | ms | 76.10 ± 0.41 (1.13×) | 86.37 ± 0.37 (1.00×) | 67.33 ± 1.00 (1.28×) | 77.97 ± 0.41 (1.11×) | 66.21 ± 0.69 (1.30×) |
| mini-sql/tpch | ms | 98.32 ± 0.57 (0.96×) | 94.20 ± 0.61 (1.00×) | 93.54 ± 0.37 (1.01×) | 124.33 ± 2.16 (0.76×) | 103.29 ± 1.37 (0.91×) |
| mini-uv/crates-10k | ms | 63.13 ± 0.32 (1.25×) | 78.95 ± 0.41 (1.00×) | 60.08 ± 0.37 (1.31×) | 83.39 ± 0.51 (0.95×) | 78.26 ± 0.50 (1.01×) |

Build cost and size (one release binary per configuration):

| Build | Clean s | One-file rebuild s | Stripped B | .text B |
|---|---:|---:|---:|---:|
| blood | 1.971 | 2.575 | 271040 | 210768 |
| cpp | 6.726 | 1.083 | 115240 | 101213 |
| rust | 4.028 | 3.474 | 455304 | 351071 |
| zig-safe | 24.359 | 12.691 | 489232 | 408074 |
| zig-fast | 22.361 | 10.134 | 309784 | 270603 |
