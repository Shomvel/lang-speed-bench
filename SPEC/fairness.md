# Fairness in cross-language benchmarks

For Go, Java, Node and the two Bun builds, see the
[runtime-v1 alignment notes](runtimes.md). That comparison allows the
host runtime's allocator and JIT, retains the application algorithms and
uses only shared, stable cases in each workload summary.

The current [paired-v2 rules](rules.md#paired-comparisons-paired-v2)
fix the work, safety constraints and build budget before collecting samples.
The [implementation notes](alignment.md) cover all ten workloads.
See [the v1 follow-up](#what-paired-v1-missed) for a reproducible failure
of the first stability test, and [the original audit](#audit-of-the-9392ed5-baseline)
for the earlier implementation and measurement issues.

Comparing native languages on the same workload sounds straightforward until
the first real disassembly and counter audit. Equal output does not imply equal
work, and identical source syntax does not imply equal fairness. Three common
definitions of fairness pull in different directions:

1. **Line-for-line parity** translates the same control flow, data layout and
   statement structure into every language. It is easy to audit and prevents
   algorithmic shortcuts, but it imposes a *translation tax*: an idiom that is
   zero-cost in one language can trigger hidden penalties in another.
2. **Idiomatic-optimal parity** freezes the algorithm family, asymptotic work,
   safety contract and observable behavior, while letting each language express
   the solution using its natural, zero-magic idioms so the compiler receives
   the full semantic information the language can provide.
3. **Whole-stack reality** treats the implementation, compiler, standard
   library and runtime as one unit (as in [the benchmark rules](rules.md)).
   Under this view, differences in standard containers, safety semantics,
   aliasing rules or dynamic-library startup are real costs of choosing a
   stack, not distortions to hide.

Line-for-line alignment was the right starting point for establishing a
verified baseline with zero algorithmic drift. Going forward, however,
flattening every contender down to a lowest-common-denominator translation
penalizes languages for the very abstractions that define them. The target
standard for this repository is **idiomatic-optimal parity inside a frozen
algorithmic contract**: align *upward* to each language's clean, idiomatic
best practice rather than *downward* to the slowest shared phrasing.

## What stays frozen, what is unfrozen, and what is signal

A useful benchmark separates accidental friction from genuine language and
compiler differences.

### Hard boundaries (always frozen)

- **Algorithm family and complexity**: every contender runs the same core
  algorithm (e.g., two-level 512-slot Huffman plus single-byte-table CRC32,
  iterative JSON tape, 128-slot epoll HTTP/1.1, order-32 B+ tree, push/pull
  BFS with thresholds 15 and 18, 4×4 16×16-tile rasterizer, 1st-UIP CDCL,
  MVP bytecode interpreter without JIT, 1,024-lane vectorized SQL with the
  specified hash/mixer, finite-domain PubGrub).
- **No shortcuts outside the language**: no FFI, hand-written SIMD intrinsics,
  inline assembly or external library implementing a measured operation.
- **Same platform and baseline rules**: pinned `x86-64-v3` target, system
  allocator (glibc), no PGO or `-march=native`, and identical byte-for-byte
  oracle checks plus clean rejection of invalid inputs.

### Language expressiveness zone (unfrozen, upward-aligned)

Within the frozen algorithm, each language should use its idiomatic,
non-hacky expression so the benchmark measures the language and compiler rather
than translation artifacts:

- **Types and compile-time abstraction**: unsigned integers for nonnegative
  coordinates and counts; typed page/node structs, slices/spans, and
  compile-time specialization (`template`, Rust generics, Zig `comptime`) that
  let the compiler prove bounds statically and remove runtime mode branches.
- **Natural container and buffer idioms**: `back()`, `pop_back()`, `truncate()`,
  or `erase()` instead of `resize()` on shrink-only paths; inline fixed buffers
  when the spec already bounds maximum size (such as 4 KiB HTTP output slots);
  reused scratch stacks and buffers rather than per-record zero-fills.
- **I/O and allocation hygiene**: reading input files without redundant
  pre-zeroing or whole-file copies; reserving container capacity when the
  workload's scale is known or cleanly estimable from the input so core
  algorithms are not drowned out by growth reallocations.
- **Semantically equivalent compiler flags**: flags that match peer language
  semantics without relaxing IEEE or contract rules (for example,
  `-fno-math-errno` in C++, since Rust, Zig and Blood do not set `errno` on
  `sqrt`).
- **Comparable concurrency primitives**: in multi-threaded workloads, allowing
  a small, standard-library reusable worker pool in languages whose stdlib does
  not bundle one, rather than comparing per-level OS thread creation against a
  persistent runtime pool.

### Genuine stack signal (preserve and report transparently)

Once accidental handicaps are removed, the remaining gaps are the actual signal
the benchmark exists to measure and should never be artificially equalized:

- **Semantic information given to the optimizer**: Rust `&mut` `noalias`
  guarantees vs C++ aliasing rules, bounds-check elimination from slice types,
  and auto-vectorization across compiler backends (Clang/LLVM, Rust/LLVM, Zig,
  Blood).
- **Safety-model costs**: `unchecked` (C++, Zig Fast) vs safe wrapping
  arithmetic (Rust) vs safe checked arithmetic and bounds (Blood, Zig Safe).
- **Standard-library and runtime mechanisms**: genuine differences when dynamic
  growth is unavoidable (such as a `Vec` allocation that glibc may remap
  versus a `std::vector` that allocates new storage and moves the elements),
  compilation speed, binary size, and short-process startup overhead.
  Report these alongside `user`/`sys` time, minor faults, peak RSS and
  hardware counters.

## What paired v1 missed

The [v1 report](../results/20261224-linux-x86_64-v3-paired-v1/report.md)
showed Zig Fast at 0.99× C++ on Silesia. **Do not use that ratio to
compare the implementations.** The speed probe changed gradually across
rounds. No adjacent step in the central part of either sorted series
reached 8%, yet the middle 60% of each series spanned almost 19%.

![Silesia probe times decline around round 13. Sorted values bridge the gap in small steps.](../results/diagnostics/silesia.png)

[Figure source](../results/diagnostics/plot_silesia.py) · [Raw samples](../results/20261224-linux-x86_64-v3-paired-v1/samples.jsonl)

| Silesia probe series | Largest central step | P80 / P20 − 1 | IQR / median |
|---|---:|---:|---:|
| C++ | 6.32% | 18.73% | 16.55% |
| Zig Fast | 4.55% | 19.05% | 14.31% |
| Both, same CPU | 3.09% | 19.00% | 16.55% |
| v2 limit (any one suffices) | 8% | 8% | 5% |

Reproduce these values from the verified samples:

```sh
python3 -B results/diagnostics/stability.py results/20261224-linux-x86_64-v3-paired-v1 > v1.csv
```

Of 144
comparisons, v1 withheld 27. Applying just the new checks for which data
exist flags at least **31 more**: one Silesia comparison, nine with
unstable HTTP batch p99s and 21 short invocations (17 JSON, four SAT).
The 52 comparisons without probes in v1 include all HTTP cases and all
four-core file commands. Missing observations cannot establish stability.
This is a sensitivity check, not a replacement result for the old binaries.
The probe measures CPU time for fixed work and cannot identify a clock
frequency or establish why it changed.

In v2, test each worker CPU after each measured file command and HTTP
throughput window. Check HTTP latency after warming every socket and
pinning each client thread to a separate CPU. Run the BFS diagnostics
next to the scored BFS block, warm all five modes and suppress unstable
estimates. Keep profiles separate from timing. The [build contract](rules.md#release-build-budget)
sets the same CPU budget and rejects debug sections in all measured ELFs.

The [same-guest A/B experiment](../results/diagnostics/paired-v2/) compares
the old and revised implementations on all 36 cases. It includes the
[actual dispatch and search paths](../results/diagnostics/paired-v2/codegen.md),
the [event streams](../results/diagnostics/paired-v2/traces/) and a
[separate BFS memory check](../results/diagnostics/paired-v2/bfs/).
For 101 of 180 case/build combinations, the four adjacent pairs changed
in both directions. Keep these measurements separate from the scored run.

## Audit of the `9392ed5` baseline

Inspecting all ten workloads, the drivers, the build plans and the hardware
counters from [20261224-linux-x86_64-v3](../results/20261224-linux-x86_64-v3/)
identified three categories of distortion in the published baseline.
The [first implementation comparison](../results/diagnostics/implementation/)
measured changes from that baseline to the v1 implementations in one guest.
Loader, allocator and CPU clock explanations are hypotheses unless tested
separately.

### 1. Accidental costs and how they were addressed

These are observations from the **original** run. CPU times and fault
counts below are medians across the 25 rounds. Instructions and cycles
come from separate user-mode profiles. Differences between builds do
not measure the isolated cost of a single statement. See also the
[original audit text](https://github.com/Shomvel/lang-speed-bench/blob/13e639d1f4e123838c2143512ce186ec3b59b185/SPEC/fairness.md).

| Area | Implementation in `9392ed5` | Observation in the original run | Change |
|---|---|---|---|
| C++ input and SQL columns | [The driver](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/harness/plugins/driver.cpp.in) created a zeroed vector before reading. [SQL](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/subsystems/mini-sql/cpp/catalog.hpp) used `resize(rows)` before decoding every cell. | On BFS 1t, C++ used 15.4 ms more system CPU and 11.8 ms more user CPU than Rust. On SQL it used 6.8 ms more system CPU but 4.8 ms less user CPU. | Allocate input for overwrite. Reserve column capacity and append the decoded cells. |
| Zig file and output handling | [The driver](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/harness/plugins/driver.zig.in) used `readFileAlloc` with `c_allocator`, which could require a fresh buffer to test EOF. [JSON](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/atomic/jq/zig/main.zig) also called `toOwnedSlice()`. | Zig Fast had 32,820 more minor faults than C++ on BFS 1t, and 6,217 more than Rust on SQL. | Read the stat size into an exact allocation, then return the output list without shrinking it. |
| C++ math calls | [The build](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/harness/plugins/cpp.py) omitted `-fno-math-errno` for [Wasm numeric operations](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/subsystems/mini-wasm/cpp/numeric.cpp). | The C++ interpreter retired 194M more instructions than Rust on the same LLVM 21.1.8 backend. | Allow math operations without observable errno; keep IEEE behavior and contraction settings. |
| Wasm dispatch and storage | [C++](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/subsystems/mini-wasm/cpp/machine.cpp) used `resize()` to shrink, indexed the last frame by size and accessed the memory vector per byte. | C++ took 81.57 ms on CoreMark; the other four builds took 65.66–75.32 ms. | Permit native dispatch and stack operations, including C++ `back()`, `pop_back()`, suffix erasure and local byte pointers after guest bounds checks. |
| Raster spans and blending | [C++](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/atomic/raster2d/cpp/main.cpp) and [Rust](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/atomic/raster2d/rust/main.rs) used signed coordinates for nonnegative indices; C++ also used signed blending arithmetic. | C++ retired 427.5M instructions and Rust 388.0M, versus 248.2M in Zig Fast. | Use unsigned indices and spans or local pointers. Keep winding and signed geometry signed. |
| JSON scratch storage | A 512-element scratch stack was local to each parse. [Blood](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/atomic/jq/blood/main.blood) used a three-way comparison for key equality. | On the single-process access/name filter, Rust and Blood used 22.0M and 48.6M more cycles than C++. | Reuse the parser stack and check length before comparing bytes. |
| Inflate error handling | C++ and Blood used a sticky failure flag. Rust and Zig propagated errors on each bit read. Rust updated a referenced position in the copy loop. | Rust retired 156.2M instructions on the synthetic files versus C++'s 113.9M. | Allow low-overhead error handling and use a local copy cursor in Rust. |
| HTTP slot output and JSON | Only Zig stored the 4 KiB output array inline. Blood escaped control bytes unreachable in the two fixed strings. | Blood and Zig Fast reached 0.92× and 0.97× the C++ throughput on JSON with one worker. | Use inline output arrays throughout, omit the unreachable escape and scan fields in one pass after framing. |

### 2. Signal-to-claim confounders (re-scope or separate)

- **`mini-uv` and `jq` large-document growth**:
  The original implementations grew large vectors from small allocations.
  Rust and Blood can use glibc `realloc`, which may resize or remap large
  allocations without copying their contents. C++ `std::vector` and Zig's
  C allocator can require a new buffer and copy. For `mini-uv` the gap
  between C++ and Rust medians was 17.28 ms of elapsed time, 12.45 ms of
  system CPU time and 15.05 MiB of peak RSS. These differences are consistent
  with allocation costs but do not establish which system calls ran or
  how much each contributed. Allow bounded, input-derived reservations
  in all four implementations.
- **`btree` flat raw-offset arena**:
  The original arena used `u64` offsets and a runtime key width. Across
  the two traces Rust, Blood and Zig Safe retired 1.95–2.71 times as many
  instructions as C++. These counts do not isolate bounds checks or
  vectorization. The [current contract](04-btree.md) keeps B=32 and the
  operation sequence but permits typed pages and key specialization.
  In the [same-guest profiles](../results/diagnostics/implementation/profiles.csv),
  instruction counts fell by 12.7–59.2% across the ten build/width pairs;
  elapsed time did not always fall.
- **`bfs/4t` serial I/O and threading primitive**:
  Reading and decoding the 123.8 MiB CSR graph was serial in both modes.
  The historical end-to-end 4-thread speedups were 1.01–1.16×; the old
  run did not measure the read/decode phase separately. In addition, Blood
  uses a persistent task pool while C++, Rust and Zig spawn three fresh OS
  threads per level. A clean parallel benchmark should allow reusable worker
  threads across all languages and either separate or amortize graph loading.
- **`http/4w` offered load**:
  For plaintext the five builds clustered at 3.98–4.02M req/s, with
  5.99–6.66 server core-seconds (median of user + system time) out of about
  8.42 available. JSON clustered at 3.83–3.88M req/s. The original run did
  not measure client CPU, so the data suggest a load limit but cannot
  isolate `wrk` from scheduling, connection placement or the loopback stack.
  See the [client calibration](../results/diagnostics/http/) for the new load.

### 3. Measurement hygiene

- **Separated timing distributions**:
  In the [original samples](../results/20261224-linux-x86_64-v3/samples.jsonl)
  for `jq/access/select/1t`, the largest central gap in Blood's sorted times
  lies between 53.18 and 70.88 ms, leaving 13 of 25 on the slow side. C++
  had 11 on the slow side of its own gap; the other three builds had 12 each.
  The original ratio of medians for Blood was 0.643. Pairing by round gives
  0.863. For Zig Fast on `zlib/silesia`, the figures are 0.865 and 0.926.
  Both comparisons would trigger `split` and `drift` under the
  [paired rules](rules.md#paired-comparisons-paired-v2). These calculations
  illustrate sensitivity using the original schedule. That run had no
  frequency telemetry or speed probes; the cause is unknown.
- **Process startup on millisecond cases**:
  C++ dynamically linked `libstdc++.so.6` and `libm.so.6`. The medians on
  `cdcl-sat/3col60_5_9` spanned 2.49–3.04 ms, including process startup.
  The historical run did not separate loading from the solve. Keep
  whole-process timing transparent and avoid drawing solver conclusions
  from these short invocations.

## Review checklist for changes

Before accepting an implementation update or a new language plugin, check:

1. **Same algorithm, idiomatic expression**: does every contender run the same
   frozen algorithm without forcing one language into another language's
   anti-patterns (wrong signedness, `resize` for truncation, per-call stack
   zeroing, redundant file copies)?
2. **Compiler gets the language's real semantics**: are types, slices,
   generics/`comptime`, and semantically equivalent flags (such as
   `-fno-math-errno`) used cleanly without unsafe escapes or hand-tuned SIMD?
3. **Signal matches the workload name**: inspect `user_s`, `system_s`,
   `minor_faults`, `peak_rss_kib`, `instructions`, `cycles` and
   `branch-misses`. If `system_s`, page faults, client saturation or loader
   startup explain most of the gap, investigate before attributing it to
   language speed.
4. **No ranking across separated timing regimes**: inspect the same-round
   ratios and flags, retain all observations and withhold flagged ratios.
5. **Document genuine stack differences**: when a real gap remains (aliasing
   rules, safety checks, `mremap`, runtime pool, startup cost), keep it and
   record it plainly in [alignment.md](alignment.md).
