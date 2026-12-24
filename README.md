# lang-speed-bench

A reproducible comparison of Blood, Rust, Zig and C++ on Linux x86-64-v3.
One Aligned Native track, with safety settings disclosed per build. Benchmarks
cover DEFLATE decompression, streaming JSON queries and single-worker HTTP/1.1.

Scores require independent byte checks and a full, interleaved run in one offline
Linux sandbox. Changes to the benchmark and its results are proposed by pull request.
