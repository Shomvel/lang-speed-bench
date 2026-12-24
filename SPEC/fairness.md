# Fairness in cross-language benchmarks

Baseline reviewed: [9392ed5](https://github.com/Shomvel/lang-speed-bench/tree/9392ed57c2b3a84aa598d6645c5c85a3c6866cea)
and its [published run](../results/20261224-linux-x86_64-v3/report.md).

**Implementation status:** the [paired-v1 alignment notes](alignment.md)
describe the changes in the current sources. The observations below refer
to the original programs. Source links in the audit point to that snapshot.
Explanations involving the loader, allocator or CPU clock are hypotheses:
the historical counter data alone do not isolate their individual effects.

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
  growth is unavoidable (such as glibc `realloc`/`mremap` in `Vec` vs C++
  `std::vector` lacking trivial relocation), compilation speed, binary size,
  and short-process startup overhead—reported alongside `user`/`sys` time,
  minor faults, peak RSS and hardware counters so readers can see *why* a
  number moved.

## Audit of the `9392ed5` baseline

Inspecting all ten workloads, the drivers, the build plans and the hardware
counters from [20261224-linux-x86_64-v3](../results/20261224-linux-x86_64-v3/)
identified three categories of distortion in the published baseline.

### 1. Accidental handicaps and translation taxes (fix unconditionally)

| Area | What happened in `9392ed5` | Measured impact | Idiomatic upward fix |
|---|---|---|---|
| **C++ driver & SQL load** | [`driver.cpp.in`](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/harness/plugins/driver.cpp.in) uses `std::vector<uint8_t> in(n)` (pre-zeroing the entire input before `fread`); [`mini-sql/cpp/catalog.hpp`](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/subsystems/mini-sql/cpp/catalog.hpp) calls `c.cells.resize(rows)` (pre-zeroing 27.7 MiB before overwriting every element). | +15.4 ms `sys` / +11.8 ms `user` on `bfs` (123.8 MiB); +5.6 ms `sys` on `mini-sql`, erasing C++'s 5.0 ms user-time lead over Rust. | Allocate uninitialized input storage (e.g., `make_unique_for_overwrite`) and reserve/fill column buffers without pre-zeroing. |
| **Zig driver & `jq` return** | [`driver.zig.in`](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/harness/plugins/driver.zig.in) calls `readFileAlloc` with `std.heap.c_allocator`, which lacks `realloc`/`remap`; EOF growth + `toOwnedSlice` copies every input file (~1.5×) and `ReleaseSafe` poisons the unused 0.5× tail with `0xaa`. [`jq/zig/main.zig`](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/atomic/jq/zig/main.zig) also calls `out.toOwnedSlice()`. | +43.5 ms `sys` (+32.8k faults) on `bfs/1t`, +11.3 ms `sys` on `mini-sql` (dropping Zig Fast from #2 user time to `0.92×`), +3.8 ms on `zlib/synthetic`, +3,260 faults on every `jq/access` case, and +14–66 MiB RSS in `zig-safe`. | Stat exact file size, allocate once and `readAll`; return the owned slice directly without shrink-copying in `jq`. |
| **C++ build flags (`-fno-math-errno`)** | [`harness/plugins/cpp.py`](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/harness/plugins/cpp.py) omits `-fno-math-errno`. `std::sqrt` in [`mini-wasm/cpp/numeric.cpp`](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/subsystems/mini-wasm/cpp/numeric.cpp) calls libm `sqrtf`/`sqrt`, making `wasm_numeric` `writeonly` instead of `memory(none)`. | Forces `wasm_execute` to reload `Store`/`Machine` pointers around every numeric op; unchecked C++ executes +194M (+16.8%) more instructions than safe Rust on the same LLVM 21.1.8 backend. | Add `-fno-math-errno` to the C++ release flags. |
| **`mini-wasm` C++ translation tax** | Mechanical 1:1 port into [`mini-wasm/cpp/machine.cpp`](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/subsystems/mini-wasm/cpp/machine.cpp) calls `std::vector::resize()` on every branch/return (instead of shrink-only `truncate`), computes `frames[frames.size() - 1]` on a 24-byte `Frame` every instruction (`sdiv exact 24` + multiply by 24), and reloads `s.bytes._M_start` every byte due to `uint8_t*` aliasing. | Makes unchecked C++ (`81.57 ms`) the slowest of all five builds on CoreMark (`zig-fast 1.24×`, `rust 1.22×`, `zig-safe 1.10×`, `blood 1.08×`). | Use `vm.frames.back()`, `pop_back()`/`erase()` for shrink-only truncation, and a local `uint8_t*` pointer in `access_memory`. |
| **`raster2d` signed vs unsigned** | [`raster2d/cpp/main.cpp`](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/atomic/raster2d/cpp/main.cpp) and [`raster2d/rust/main.rs`](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/atomic/raster2d/rust/main.rs) use signed `int`/`i32` across `Canvas`, `Edge.end`, `Crossing.x` and `span()` (plus signed `/255` and `uint8_t*` reloads in C++), while Zig and Blood use unsigned `u32`. | Signed `/4`, `/16`, `%16` insert 3 `test+cmovns` fixups into the loop-carried chain of `span()` (28 vs 17 insns/iter; IPC 2.63–2.69 vs 3.38–3.49), creating the `1.29–1.78×` Zig/Blood gap. | Use unsigned `u32`/`uint32_t` for nonnegative coordinates and indices in C++ and Rust; pass `std::span<uint8_t>` with local pointers in C++. |
| **`jq` stack zeroing & Blood key compare** | `stack[512]` is local in `parse_value`, so Rust/Blood zero 4 KiB and `zig-safe` poisons 4 KiB on every record (614 MB across 150k NDJSON lines), while C++/Zig Fast leave it uninitialized. [`jq/blood/main.blood`](https://github.com/Shomvel/lang-speed-bench/blob/9392ed57c2b3a84aa598d6645c5c85a3c6866cea/workloads/atomic/jq/blood/main.blood) uses three-way `std.bytes.cmp` in `field()` without a length short-circuit. | +22M cycles in Rust and +48.6M cycles (+64–104M insns) in Blood on `jq/access/{name,select}`. | Store `stack` inside `Parser` to reuse across records; compare slice lengths before bytes in Blood's `field()`. |
| **`zlib` error flow & Rust copy loop** | C++ and Blood use a sticky `b.ok` flag; Rust and Zig propagate `Result`/`!` on every `take`/`decode` (+17% cycles on `silesia`). Rust mutates `*pos` through `&mut usize` in the match-copy loop, inhibiting bounds-check hoisting (+37% insns on `synthetic`). | Skews `zlib` by 4–10% unrelated to Huffman or CRC32 codegen. | Allow each language its idiomatic low-overhead hot loop (local `pos` in Rust; consistent error-handling style). |
| **`http` buffer & escape asymmetry** | Zig stores `output: [4096]u8` inline (allowing `zig-fast` to constant-fold `/json` `quote()`, `-33 ins/req`), while C++/Rust/Blood heap-allocate; Blood adds an extra `c < 32` `\u00XX` branch in `quoted()` (`+403 ins/req`) but parses requests in 2 passes instead of 4. | Pulls Blood down on `json/1w` (`0.92×`) and lifts Zig Fast (`0.97×`). | Upgrade C++/Rust/Blood to inline 4 KiB output storage, drop Blood's dead `c < 32` branch, and permit single-pass parsing in all four. |

### 2. Signal-to-claim confounders (re-scope or separate)

- **`mini-uv` and `jq` large-document growth (`mremap` vs `operator new`)**:
  Neither `mini-uv` nor `jq` (which froze initial tape capacity at 4,096 slots)
  pre-sizes multi-megabyte vectors. Because Rust and Blood import glibc
  `realloc`, large vectors grow in place via Linux `mremap`, while C++
  `std::vector` and Zig `c_allocator` allocate, copy and unmap on every growth.
  In `mini-uv`, that single effect explains **71% of the wall-time gap**
  (+12.3 ms `sys`) and **100% of the RSS gap** (24.8 vs 39.8 MiB) between Rust
  and C++. While `mremap` is a genuine `Vec` vs `std::vector` property, a
  PubGrub or JSON-parser benchmark should either allow sensible capacity
  reservation from input length or report parsing/allocation separately from
  solving.
- **`btree` flat raw-offset arena**:
  Freezing a single flat `u64` arena indexed by dynamic offsets
  `a[p + 2 + width * i]` with a runtime `width` field prevents safe languages
  from using typed pages, per-page slices, or compile-time specialization to
  eliminate bounds checks and enable vectorization (causing 2.0×–2.7×
  instruction growth in Rust, Blood and Zig Safe). Under idiomatic-optimal
  parity, the contract should freeze the B=32 B+ tree algorithm and operation
  trace while allowing typed pages and compile-time `width` specialization.
- **`bfs/4t` serial I/O and threading primitive**:
  Reading and decoding the 123.8 MiB CSR graph takes >60% of wall time
  single-threaded, capping 4-thread speedups at 1.01–1.16×. In addition, Blood
  uses a persistent task pool while C++, Rust and Zig spawn three fresh OS
  threads per level. A clean parallel benchmark should allow reusable worker
  threads across all languages and either separate or amortize graph loading.
- **`http/4w` client saturation**:
  At four server workers, every build—including `zig-safe`—has 20–30% idle CPU
  headroom (`5.96–6.65 s` of `8.42` core-seconds). All builds cluster at
  3.98–4.02M req/s because the `wrk` client on CPUs 4–7 is the bottleneck.

### 3. Measurement hygiene

- **Host frequency shifts (bimodal distributions)**:
  In `20261224-linux-x86_64-v3/samples.jsonl`, rounds 10–22 on
  `jq/access/select/1t` experienced a ~1.6× slowdown across all five builds.
  Blood landed 13/25 samples on the slow side (`70.88 ms`, `0.64×`, MAD 20.6%)
  while the other four landed 12/25 (`45.56–51.14 ms`), even though Blood runs
  at `0.89–0.93×` on `select/4t` and earlier pilots. The same bimodal cliff
  placed `zig-fast` (`0.87×`, 13/25 slow rounds) behind `zig-safe` (`0.89×`,
  8/25 slow rounds) on `zlib/silesia`. Future runs should record CPU frequency
  telemetry and flag or rerun bimodal cycles rather than publishing a median
  sitting on a regime boundary.
- **Process startup on millisecond cases**:
  Linking `libstdc++.so.6` and `libm.so.6` adds ~0.4–0.5 ms of loader overhead
  per process. On 200 ms workloads this is noise; on `cdcl-sat/3col60_5_9`
  (2.5–3.0 ms) it accounts for almost the entire `1.11–1.22×` spread. Keep
  whole-process timing transparent, and avoid drawing solver conclusions from
  sub-5 ms invocations.

## Review checklist for changes

Before accepting an implementation update or a new language plugin, check:

1. **Same algorithm, idiomatic expression**: does every contender run the same
   frozen algorithm without forcing one language into another language's
   anti-patterns (wrong signedness, `resize` for truncation, per-call stack
   zeroing, redundant file copies)?
2. **Compiler gets the language's real semantics**: are types, slices,
   generics/`comptime`, and semantically equivalent flags (such as
   `-fno-math-errno`) used cleanly without unsafe escapes or hand-tuned SIMD?
3. **Signal matches the workload name**: inspect `user_s`, `sys_s`,
   `minor_faults`, `peak_rss_kib`, `instructions`, `cycles` and
   `branch-misses`. If `sys_s`, page faults, client saturation or loader
   startup explain most of the gap, investigate before attributing it to
   language speed.
4. **No regime-boundary medians**: verify that no case exhibits a bimodal
   host slowdown splitting 25 rounds near the 12/13 median boundary.
5. **Document genuine stack differences**: when a real gap remains (aliasing
   rules, safety checks, `mremap`, runtime pool, startup cost), keep it and
   record it plainly in [alignment.md](alignment.md).
