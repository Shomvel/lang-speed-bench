# 05 · Direction-optimizing BFS

The comparison unit is one process reading one CSR file, decoding the graph
and traversing it from each of four roots. Compare `1t` with `4t` separately.
Both modes emit identical distance histograms. This is a kernel based on
[Beamer et al.'s direction-optimizing BFS](https://doi.org/10.1109/SC.2012.50)
and the [GAP Benchmark Suite](https://github.com/sbeamer/gapbs/blob/master/src/bfs.cc),
not a run of the GAPBS executable.

## Graph

[bench.py](../workloads/atomic/bfs/bench.py) generates the full graph offline
in Python 3.12. Seed `0xBEEFB305`, scale 20, edge factor 16: shuffle vertex IDs
with one `random.Random` stream, then draw 16,777,216 R-MAT pairs. Use initiator
probabilities (0.57, 0.19, 0.19, 0.05). Each 80-bit draw supplies five low-to-high
16-bit indexes. Each lookup selects four consecutive quadrants by the joint
CDF (lexicographic quadrant order, integer midpoint bins). Accumulate the
five groups most-significant coordinates first, then map through the shuffle.
Drop loops, sort and deduplicate unordered pairs, and write both directions.
No sort or graph construction runs inside the workload.

The resulting `rmat20.csr` has **1,048,576 vertices**, 31,403,494 directed
arcs, sorted neighbor lists and roots 1, 2, 3, 5 (first four vertices with
degree at least two). The second file `islands.csr` is correctness-only.
The file digests are checked in `bench.py`.

Input, all words little-endian u32: ASCII `BFS1`, vertex count n, arc count
m, root count k, k roots, n+1 CSR offsets, m neighbors. Require 1 ≤ n ≤
2²², m ≤ 2²⁸ and 1 ≤ k ≤ 64. Check exact byte count, vertex bounds and
monotone offsets spanning [0,m] on input. Symmetry is a construction
invariant. The timed path decodes offsets and neighbors into owned u32 arrays.

## Traversal

* Per root allocate zeroed atomic u32 marks (zero unseen, distance + 1
  visited), a u32 queue reserved for n vertices, and a bitmap of ⌈n/64⌉ u64s.
* Start with the root, remaining work m, scout work equal to root degree.
  Enter bottom-up when scout exceeds floor(remaining / 15). Otherwise
  subtract scout and expand the current queue's outgoing edges top-down;
  the next scout is the sum of degrees of newly discovered vertices.
* In bottom-up mode regenerate the current frontier bitmap every level.
  For each unseen vertex stop at its first neighbor in the bitmap. Switch
  back to top-down when the new frontier is smaller than the previous one
  and at most floor(n / 18), resetting scout to 1.
* Split the queue (top-down) or vertex range (bottom-up) into contiguous
  intervals [⌊i × size / workers⌋, ⌊(i+1) × size / workers⌋). A lane starts
  with a private 256-element queue that can grow. On a zero mark load,
  claim by relaxed compare-and-swap in `4t`, by a relaxed store in `1t`.
  Merge the local queues in lane order after joining. No lock is taken
  during discovery. Queue order can differ; distances cannot.
* C++, Rust and Zig use the caller plus three scoped/joined threads per
  parallel level. Blood uses `std.tasks.run_workers` on the native task pool
  (set `BLOOD_THREADS=4`; fail if width is below four). Worker startup and
  joins are included. Do not compare across different masks.

## Oracle

For each root emit little-endian u32 root, unreachable count, number of
nonempty levels, and one count for every level starting at distance zero.
The independent Python oracle uses a plain FIFO and an integer distance array;
it has no bitmap, direction heuristic, or CAS. Full output: 148 bytes, SHA-256
`5b4cd30ef82bb59d9dff9da53bf921be03e3808f4234318d7310736fe236306f`.
Each root has 403,211 unreachable vertices. Use
`python3 workloads/atomic/bfs/verify.py BIN ...` to additionally exercise
shared destinations, isolated vertices, word-boundary sizes, malformed CSR
and random graphs against all built drivers.
