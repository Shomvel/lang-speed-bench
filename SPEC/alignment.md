# Alignment of the ten implementations

Scope: the **paired-v2** implementation. See also the
[paired-v1 notes](https://github.com/Shomvel/lang-speed-bench/blob/e4a77dbfbab0a2c6fed03d8b00a4c2a6f1bd8525/SPEC/alignment.md).
For the previous, mechanically
aligned baseline, read the [original notes at 11668ab](https://github.com/Shomvel/lang-speed-bench/blob/11668abf53987ab2d223abc7956137a72b7a1d14/SPEC/alignment.md)
and the [fairness audit of 9392ed5](fairness.md).
The unit under test is a release application, including its driver,
runtime and standard data structures. Equal output is necessary but
does not by itself establish equal work. The comparisons below cover the
source structure, the independent output checks and the compiled programs.

## Source and oracle cross-check

The counts are per build: **36 timed cases, 98 checks**, including 26
intentional clean rejections. One invocation can contain multiple files,
threads, queries, protocol exchanges or specification assertions. Neither
the input generator nor the independent reference is linked into a contender.

| Source | Cases / checks | Work shared across implementations | Independent observation |
|---|---:|---|---|
| [Inflate](../workloads/atomic/zlib) | 2 / 42 | 64-bit bit reader, 512 primary Huffman entries plus suffix tables, forward overlap copies and a CRC32 pass | [Raw bytes and gzip](../harness/oracles/inflate.py) for 16 files, both batches and 24 edge cases |
| [JSON](../workloads/atomic/jq) | 17 / 31 | Iterative parser, four-word tokens, decoded-string arena, fixed filters, ordered serialization | [jq](../harness/oracles/queries.py) runs on the whole document, including for the four-process projections; depth 512 uses a known compact fixture |
| [HTTP](../workloads/atomic/http) | 6 / 2 | Nonblocking epoll, 128 slots per process, 8 KiB input and 4 KiB output, 16-response batches, user code handles framing, routes and writes | [Wire transcript](../harness/oracles/http.py) at each worker count, including fragmented and invalid requests, slow reader and reuse-port distribution |
| [B+ tree](../workloads/atomic/btree) | 2 / 4 | 32 slots per page, two key widths, split before descent, borrow then merge, free list and root collapse | [Direct addressing](../workloads/atomic/btree/bench.py), ordered scans and seven folds over each trace |
| [BFS](../workloads/atomic/bfs) | 2 / 7 | CSR decode, queue/bitmap switching, scout thresholds 15 and 18, private frontiers and atomic discovery in four-lane mode | [FIFO traversal](../workloads/atomic/bfs/bench.py) checks whole distance histograms, including unreachable vertices, plus separate decode and repeated-traversal modes |
| [Raster](../workloads/atomic/raster2d) | 1 / 2 | FP32 cubic subdivision, active edges, 4 × 4 coverage, 16 × 16 premultiplied tiles | [Integer Bernstein evaluation](../workloads/atomic/raster2d/bench.py) and full RGBA frame, including a translucent test scene |
| [CDCL](../workloads/atomic/cdcl-sat) | 3 / 3 | Two watches in a clause arena, first UIP, integer VSIDS heap, phase saving, restarts and stable compaction | [Clause and proof checker](../workloads/atomic/cdcl-sat/bench.py) validates two assignments and 788 RUP steps for UNSAT |
| [Wasm](../workloads/subsystems/mini-wasm) | 1 / 2 | Decode, validate, lower, link, interpret 172 MVP opcodes using explicit frames and a value stack | [Spec and V8](08-mini-wasm.md): 18,903 records, then fixed-clock CoreMark result plus full exported memory; no text parser |
| [SQL](../workloads/subsystems/mini-sql) | 1 / 2 | Build B+ indexes, parse and bind SQL, operate on 1,024-row batches, hash joins and grouping, top-N heap | [SQLite](09-mini-sql.md) executes the same supplied queries, checking 190 rows from SF 0.1 plus five operator cases |
| [Resolver](../workloads/subsystems/mini-uv) | 1 / 3 | Parse projected JSON, SemVer sets, PubGrub propagation, learning and backjumping, heap-ordered installation plan | [Independent PubGrub](10-mini-uv.md) with its own SemVer parser: exact output for 50 manifests, a boundary file and one malformed input |

[The oracle manifest](../harness/oracles/paired-v1.json) maps each scored
case to a one-based check number within its workload. The digest covers
all ordered check records except the per-build observations: compact
UTF-8 JSON with sorted object keys and no whitespace. The harness reruns
the independent references, verifies every build against them and checks
the manifest before profiling. The two HTTP transcripts exercise all
routes at one and four workers. The throughput and latency clients also
verify the bytes of every response during collection.

## Application boundaries

Each directory has one implementation per language. Both Zig builds read
the same files. Per-language drivers only choose a workload, read files in
order and write output, or run the server. The timed file command includes
process creation, reading and writing, not just an inner loop. C++ uses
stdio and `make_unique_for_overwrite`, Rust `fs::read` and locked stdout,
Zig `stat` and `readAll` into one exact allocation, Blood its filesystem and
stdio effects. Zig returns the output list itself to the driver, which
writes the populated range and frees the original allocation.
Allocation, initialization, bounds checks and buffering need not cost the
same. In particular, short SAT commands are sensitive to startup costs.

| Workload | Files per language | C++ lines | Rust lines | Zig lines | Blood lines |
|---|---:|---:|---:|---:|---:|
| zlib | 1 | 202 | 306 | 242 | 223 |
| jq | 1 | 395 | 415 | 299 | 316 |
| http | 1 | 318 | 361 | 297 | 341 |
| btree | 1 | 284 | 320 | 306 | 323 |
| bfs | 1 | 237 | 245 | 224 | 154 |
| raster2d | 1 | 253 | 277 | 272 | 257 |
| cdcl-sat | 1 | 286 | 338 | 337 | 328 |
| mini-wasm | 8 | 1,833 | 2,216 | 1,647 | 1,569 |
| mini-sql | 6 | 871 | 1,200 | 865 | 881 |
| mini-uv | 7 | 664 | 847 | 698 | 638 |

Physical lines include comments, blank lines and headers, excluding the
generated driver, manifests, data and references. They describe source
organization, not complexity or effort. The same stage boundaries appear
in all four languages: Wasm separates binary, model, validation, loader,
script, machine and numeric code; SQL separates syntax, catalog, planning,
vectors and aggregation; the resolver separates index, ranges, solver,
trail, plan and lockfile. Each also has an entry module. C++ headers and
Blood package files are not separate translation units in the Rust sense.

## What changed within the algorithms

- **B+ tree:** both key widths select a specialized implementation once,
  using C++ templates, Rust generics, Zig `comptime` and Blood generic
  pages. Typed keys and values occupy separate 32-slot arrays within
  each page. All four ports use a narrowing binary search. Rust no longer
  requests the standard library's unpredictable selection on every step.
  Blood scans a bounded leaf slice and uses `std.slice.copy_from` on
  splits and merges. Both words of composite keys remain significant;
  both widths, all operations and all seven folds still run.
- **Inflate:** initialize one output of the declared size per member
  using each language's standard allocation (`std::vector::resize`,
  `vec![0; n]`, `alloc` + `@memset`, `resize_u8`). Rust checks addition
  of each match length before the forward copy. Memory reuse and zero-page
  behavior by the system allocator can still differ between processes. A
  failed bit read cannot supply a real zero. Bit readers can mark failure
  and check it at the next decision point instead of returning a result
  from each hot operation. The implementations validate lengths, copy
  overlapping matches forward and run the same separate CRC pass.
- **JSON:** the parser reuses 512 u32 indexes, clearing logical depth
  between records. Compare decoded key length before testing equality.
  The [tape size hint](02-jq.md) starts only when one value outgrows
  4,096 slots. C++ and Rust keep this reservation in a separate helper
  off the common path. C++ evaluates the emitted tape bound once before
  iterating. The projection output hint is one eighth of the input; the
  compact and entries hints use its full size. The four processes parse
  their own complete line ranges; concatenated output must match jq on
  the original unsplit input.
- **HTTP:** a slot owns its inline 4 KiB output array. After incremental
  CRLF framing, validate request-line and header bytes as they are
  scanned. Each server emits punctuation and quotes the same two printable
  ASCII strings for each JSON response. Rust uses constant array lengths,
  Zig compile-time arguments. Compilers may fold these loops; the source
  does not cache a response. C++ uses POSIX,
  Rust uses `rustix` 1.1.6, Zig uses `std.posix` and Blood uses
  `std.sys.Net` / `std.sys.Poll`. The kernel assigns connections to
  listeners. Health uses a single connection, even with four listeners.
  Read [the client contract](03-http.md) before interpreting throughput.
- **BFS:** reuse three helper lanes with the caller as lane zero for
  all roots and levels. C++ uses aligned batches, blocking condition
  variables and a single CSR end-bound lookup per vertex. Zig uses semaphores, Rust scoped threads
  and channels, Blood its task pool. The [v1 thread traces](../results/diagnostics/bfs/)
  show three extra OS threads for C++, Rust and Zig and four for Blood,
  whose runtime also starts a rescue thread. The [extra passes](05-bfs.md#separate-diagnostics)
  estimate traversal cost separately from the scored process time.
  In the [separate R-MAT allocation check](../results/diagnostics/paired-v2/bfs/),
  C++ incurred about 3,050 minor faults per additional serial pass in
  the per-level step. The glibc arena contracted after large batches.
  Each lane still starts a level with 256 entries in all four ports.
- **Raster:** nonnegative span endpoints, tile indexes and compositing
  arithmetic use unsigned integers. Edge deltas, signed winding and
  crossing arithmetic retain their signs. C++ uses native-width tile and
  byte offsets. Rust, Zig and Blood slice 16 coverage bytes and 64
  destination bytes per row. Rust walks disjoint four-byte chunks. No
  SIMD intrinsics.
- **SAT:** the four DIMACS readers recognize the same four whitespace
  bytes. Cache each watched clause's length in all four ports. The
  startup rule in [paired-v2](rules.md#paired-comparisons-paired-v2)
  withholds ratios for millisecond-scale process launches.
- **Wasm:** the interpreter dispatches with each language's switch or
  match, using typed scalar accesses after checking guest memory bounds.
  Each port handles memory opcodes directly, distinguishes local.set and
  local.tee, and updates the surviving operand in place for select, numeric
  instructions and memory growth. Stores use fixed widths.
  The spec gate exercises binary modules; 430 malformed quoted text
  assertions have no binary representation.
- **SQL:** reuse one 1,024-lane batch across queries, reserve the declared
  dictionary size and check the column extent before decoding into
  standard column vectors (`std::vector`, `Vec`, `[]u32`). Rust uses
  string slices for LIKE and zips fields with group and batch columns.
  Retain index construction and query planning on every invocation. Money
  and rates use fixed-point integers. AVG converts to binary64 for output.
- **Resolver:** reserve growable package, release and edge arrays from
  [bounded input-length estimates](10-mini-uv.md#format-and-algorithm).
  Validate names as they are scanned. Each language uses its standard
  string slicing and equality for SemVer parsing (`std::string_view`,
  `slice::split`, `std.mem.splitScalar`). Reserve pending clause space
  on backjump. Keep fresh solver state per project,
  with one selected version per package.

## Toolchain and library boundaries

Check the [build plans](../harness/plugins) against the recorded
`builds.<variant>.plan` rather than inferring options from a compiler
default. [Environment locks](../env/tools.lock.json) identify the actual
executables. The Clang / Rust LLVM pair is 21.1.8; other compilers supply
their own code generators. Targeting x86-64-v3 does not imply identical
code generation. There is no hand-written SIMD, assembly, runtime-specific
CPU tuning in the workloads or call to an external implementation of a
measured operation.

- C++ links the system C++ runtime and uses its default allocation operators.
  It disables exceptions, RTTI, FP contraction and math errno. No fast math:
  Wasm does not observe errno. Rust forbids unsafe user code, uses ThinLTO
  through the release profile, and uses the default
  system allocator. Its release arithmetic can wrap.
- Zig links libc and passes `std.heap.c_allocator` in both modes. In Zig
  0.14.1 ReleaseSafe, writes of undefined storage may become 0xAA fills,
  including unused capacity requested for input, JSON tapes, output and
  the resolver index. This can touch pages that ReleaseFast never uses.
  These fills are subject to optimization; neither allocation counts nor
  page faults alone identify them. Keep the checked allocator path and
  the same bounded hints in both builds. Blood's standard library and
  native task pool remain part of the executable. Safety tags describe user code,
  not a formal equivalence of safety properties.
- The harness records `ldd` lines and selected undefined allocation symbols
  from `nm -D`. System C++ allocation operators, malloc-family routines,
  sized and aligned delete, aligned allocation and memory mappings can appear. These imports show
  what a binary can call, not how often it allocates. The dependency check
  rejects missing libraries and common compression, JSON, database, server
  and replacement allocator libraries.
- Each variant has a fresh build directory and its own application outputs.
  [Build time](rules.md#release-build-budget) covers compiler and link
  commands on CPUs 0–7, including up to eight concurrent C++ compiles.
  The single-file edit changes an observable driver version and is verified
  by running both executables. C++ reuses unmodified objects, Cargo can
  reuse dependencies, and some compilers rebuild the application as a unit.
  These are one-off build observations, not medians of repeated cold builds.

## Reading the instruction evidence

The [inspection step](../harness/build.py) runs `objdump -dC` on the
measured clean executable. The v2 Zig and Blood commands omit DWARF and
also strip local symbols. Static totals are still available; function
names from other binaries must not be substituted. The harness keeps up
to eight matching emitted symbols
per workload. Use [the symbol export](../results/README.md#export-for-analysis)
for exact demangled names and counts. A missing standalone loop can be
inlined into its caller, while a large function can include unexecuted
paths. Compiler-generated bounds failures, outlined helpers and generic
specializations make symbol sizes unsuitable for a ranking.

Dynamic events cover a different run of the workload, outside the measured
rotations. For file workloads they cover the entire invocation; HTTP
counts belong to server processes only. The [measurement rules](rules.md)
describe how to normalize them. Do not infer cache misses, I-cache pressure
or vectorization speedups from static symbol sizes, stripped bytes or
elapsed time alone.

### Historical checks on development binaries (before paired-v1)

The [development inspection](inspection.json) covers five combined Linux
binaries. These are functional checks, not timed builds. All 50 build and
workload pairs had matching symbols. No dynamic dependency on a prohibited
library was found. Rust's ELF backtrace reader and Zig's DWARF loader do
contain decompression routines. The resolved incoming calls point to debug
readers. No path from the selected symbols to those routines remained
when excluding failure handlers. Static calls cannot rule out every
indirect edge; the separately implemented decoders and source checks
matter here.

The original whole-binary `static.instructions` used one count per
demangled name. Duplicate names can therefore undercount the executable.
On the Rust development binary 26 additional blocks sharing labels changed the total
from 100,844 to 101,843 rows when counted by emitted range. The other
four totals and all 184 selected symbol counts agreed. Current inspection
uses distinct address ranges. Keep the original receipt files intact;
do not use the old whole-binary totals for comparisons. Neither dynamic
events nor the timing loop use the disassembly counts.
