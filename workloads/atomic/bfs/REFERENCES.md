# bfs — implementation references

The [BFS contract](../../../SPEC/05-bfs.md) requires owned CSR arrays,
level-by-level discovery and a distance histogram per root. Each pass
chooses between scanning the frontier and scanning unvisited vertices.

## Upstream examples

The specification credits [Beamer, Asanović and Patterson](https://doi.org/10.1109/SC.2012.50)
and the GAP Benchmark Suite. The links below use GAPBS v1.5 to show the
algorithm. The original specification did not pin an upstream revision.

| Source | What to compare | Boundary |
|---|---|---|
| GAPBS [`DOBFS`](https://github.com/sbeamer/gapbs/blob/b5e3e19c2845f22fb338f4a4bc4b1ccee861d026/src/bfs.cc#L122-L168) | Enter bottom-up when estimated work exceeds remaining arcs / 15. Switch back when the frontier shrinks to at most n / 18. | GAPBS swaps two bitmaps in a bottom-up loop. Here every level ends with a merged queue. The next bottom-up level rebuilds one bitmap. |
| GAPBS [`TDStep`](https://github.com/sbeamer/gapbs/blob/b5e3e19c2845f22fb338f4a4bc4b1ccee861d026/src/bfs.cc#L67-L88) | Claim a neighbor, append it to a private queue and add its degree to the next work estimate. | GAPBS encodes negative degrees in its parent array. Here zero means unseen, marks hold distance + 1 and degrees come from adjacent CSR offsets. |
| GAPBS [`BUStep`](https://github.com/sbeamer/gapbs/blob/b5e3e19c2845f22fb338f4a4bc4b1ccee861d026/src/bfs.cc#L46-L64) | Stop at the first neighbor in the frontier bitmap. | GAPBS dynamically schedules OpenMP work and writes parents. Here each lane gets a contiguous interval on a symmetric graph and emits newly reached vertices. |

## In this repository

In `4t`, lane zero runs on the caller. All lanes finish before the
frontier changes. A private queue starts empty with room for 256 vertices.
The serial path claims by relaxed store; parallel discovery uses relaxed
compare-and-swap. No discovery loop holds a lock.

| Language | Source | Implementation choice |
|---|---|---|
| C++ | [`bench_bfs`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/bfs/cpp/main.cpp#L239-L266), [`bfs_walk`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/bfs/cpp/main.cpp#L177-L226) | Copy bytes into two typed arrays, checking offsets before allocating neighbors. Spans borrow the arrays. The caller and three helpers reuse four batches across levels of a root. |
| Rust | [`run`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/bfs/rust/main.rs#L258-L292), [`bfs_walk`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/bfs/rust/main.rs#L191-L221) | Collect little-endian words from four-byte chunks. Send each helper its batch and a shared level. Reclaim exclusive access after all batches return. |
| Zig | [`run`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/bfs/zig/main.zig#L222-L249), [`Level.bfs_step` and `Worker.serve`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/bfs/zig/main.zig#L95-L125) | Copy into owned slices on little-endian targets. A compile-time parameter selects the lane count. Workers wait on semaphores and retain queue capacity when clearing. |
| Blood | [`run`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/bfs/blood/main.blood#L202-L220), [`bfs_walk`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/bfs/blood/main.blood#L148-L174), [parallel passes](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/bfs/blood/main.blood#L63-L108) | Validate little-endian loads while filling mutable views. Serial discovery reuses a vector. In `4t`, `run_workers` reuses the pool but each lane returns a fresh vector per level. |

## Checks and evidence

[Cases](bench.py) time R-MAT with one and four lanes and a road-like grid
with one. The independent [FIFO traversal](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/bfs/bench.py#L175-L203) computes
all distances without direction switches. [Edge checks](verify.py) include
empty edge lists, shared targets, repeated roots and malformed CSR data.

The [buffer experiments](../../../results/diagnostics/owned-buffers/)
compared each change to its own baseline. C++ direct copies reduced
R-MAT command time (paired old/new ratios 1.075 for `1t` and 1.051 for
`4t`); the middle half of the grid ratios crossed 1. Blood's reserve-and-push
alternative changed median ratios by less than 1%. Transferring reusable
queues through mutexes showed no consistent advantage in `4t` or `4tx8`.
These are whole commands, not isolated traversal timings. The published
paired-v4 scores predate the C++ change.
