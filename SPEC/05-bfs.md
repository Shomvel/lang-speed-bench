# 05 · Direction-optimizing BFS

[Implementation references](../workloads/atomic/bfs/REFERENCES.md)

The comparison unit is one process reading one CSR file, decoding the graph
and traversing it from each listed root. Compare `1t` with `4t` separately.
Both modes emit identical distance histograms. This is a kernel based on
[Beamer et al.'s direction-optimizing BFS](https://doi.org/10.1109/SC.2012.50)
and the [GAP Benchmark Suite](https://github.com/sbeamer/gapbs/blob/b5e3e19c2845f22fb338f4a4bc4b1ccee861d026/src/bfs.cc#L122-L178),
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
degree at least two). Paired v4 times this input with one and four lanes.
The other timed input, `road-grid.csr`, uses eight roots on a shuffled
720 × 720 grid with one lane. `islands.csr` is correctness-only.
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
* In `4t` reuse one four-lane team across **all levels and all roots** of
  a graph. The caller executes lane zero. C++ uses one condition variable per
  worker and 64-byte-aligned mailboxes and batches. Zig uses semaphores.
  Rust sends an `Arc` to each of three scoped workers
  over bounded channels. The graph, marks, queue and bitmap are shared, never
  copied per dispatch. Blood's `std.tasks.run_workers` uses the process pool
  (set `BLOOD_THREADS=4`; fail if width is below four). All four lanes finish
  before any frontier mutation. Include pool startup and teardown in the
  command. In `1t` run inline without helper threads, with `BLOOD_THREADS=1`.

The budget is four **logical lanes** on CPUs 0–3. It does not require
identical kernel task counts. In the [thread lifetime check](../results/diagnostics/bfs/),
C++, Rust and both Zig builds added three threads to the caller. Blood
0.0.21 also started a runtime rescue thread. This thread manages the pool;
it is not a fifth traversal lane. The runtime shares the same four CPUs
and its costs remain in the end-to-end measurement.

## Separate diagnostics

The main `1t` and `4t` measurements remain end to end. Three extra modes
are for diagnostics only, outside the score table. `decode` runs on one core,
performs the same read, owned CSR decode and full validation, then emits
the first 16 input bytes (magic, n, m, k) without traversing. This includes
startup and teardown; it does not measure filesystem latency alone.

`1tx8` and `4tx8` read and decode once, then traverse the entire root list
eight times under the same thread budget as `1t` and `4t`, respectively.
Use fresh per-root state and emit all eight copies of the histogram stream.
On the same guest and CPU mask, the difference in elapsed times between
eight passes and one, divided by seven, estimates the incremental cost of
another complete root list. This includes allocations, merging and output,
and may reflect cache reuse. Do not treat it as a direct kernel timer or
subtract a one-core decode sample from a four-core run.

In paired-v2, warm up each mode and build twice. Rotate modes and builds
for 15 rounds immediately before scored BFS. Keep all 375 measurements
and probe every worker CPU after each invocation. Withhold estimates if
a contributing series fails the [probe rules](rules.md#paired-comparisons-paired-v4--paired-v3--paired-v2),
or the times or differences have a central 8% split, P80/P20 − 1 ≥ 20%,
IQR/median ≥ 10%, or a nonpositive difference. Flag drift when the median
one-pass time differs by ≥ 8% from its scored median, or when the median
decode time reaches the full scored 1t median. These checks protect the
diagnostic table only; they do not discard scored samples.

The [separate allocation diagnostic](../results/diagnostics/paired-v2/bfs/)
records where minor faults recur on 1tx8. It uses one instrumented C++
copy and unmodified controls; none of its observations enter the main run.

## Oracle

For each root emit little-endian u32 root, unreachable count, number of
nonempty levels, and one count for every level starting at distance zero.
The independent Python oracle uses a plain FIFO and an integer distance array;
it has no bitmap, direction heuristic, or CAS. R-MAT output: 148 bytes, SHA-256
`5b4cd30ef82bb59d9dff9da53bf921be03e3808f4234318d7310736fe236306f`.
Each root has 403,211 unreachable vertices. Use
`python3 workloads/atomic/bfs/verify.py BIN ...` to additionally exercise
shared destinations, isolated vertices, long paths, 64 alternating roots,
queue growth, word-boundary sizes, malformed CSR and random graphs against
all built drivers, including diagnostic modes.
