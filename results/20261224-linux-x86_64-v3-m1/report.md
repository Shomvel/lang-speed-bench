# Aligned Native

Source: `2b34d732f3fb1f0aca4c5040e4096f6ebc7c50ae`. 15 measured rounds, 150 samples. Two warmups discarded. No outlier removal.

Median ± MAD in ms or requests/s; parenthesized values are speedups vs C++. HTTP cells also include median p99 latency. IQR and range are in summary.json.

| Case | Unit | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---|---:|---:|---:|---:|---:|
| zlib/silesia | ms | 1328.07 ± 15.85 (0.99×) | 1317.11 ± 9.37 (1.00×) | 1332.41 ± 19.73 (0.99×) | 1427.19 ± 25.41 (0.92×) | 1336.27 ± 16.42 (0.99×) |
| zlib/synthetic | ms | 27.10 ± 0.20 (1.07×) | 28.97 ± 0.21 (1.00×) | 28.59 ± 0.28 (1.01×) | 32.31 ± 0.15 (0.90×) | 30.81 ± 0.40 (0.94×) |

Build cost and size (one release binary per configuration):

| Build | Clean s | One-file rebuild s | Stripped B | .text B |
|---|---:|---:|---:|---:|
| blood | 2.425 | 2.775 | 142432 | 111888 |
| cpp | 1.345 | 0.428 | 15120 | 8314 |
| rust | 4.477 | 2.420 | 355248 | 269999 |
| zig-safe | 23.576 | 9.233 | 372048 | 297258 |
| zig-fast | 13.844 | 1.016 | 22592 | 15469 |
