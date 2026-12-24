# Alignment of the ten implementations

Scope: measured revision [9392ed5](https://github.com/Shomvel/lang-speed-bench/tree/9392ed57c2b3a84aa598d6645c5c85a3c6866cea).
The unit under test is a release application, including its driver,
runtime and standard data structures. Equal output is necessary but
does not by itself establish equal work. The comparisons below cover the
source structure, the independent output checks and the compiled programs.

## Source and oracle cross-check

The counts are per build: **36 timed cases, 76 checks**, including 14
intentional clean rejections. One invocation can contain multiple files,
threads, queries, protocol exchanges or specification assertions. Neither
the input generator nor the independent reference is linked into a contender.

| Source | Cases / checks | Work shared across implementations | Independent observation |
|---|---:|---|---|
| [Inflate](../workloads/atomic/zlib) | 2 / 26 | 64-bit bit reader, 512 primary Huffman entries plus suffix tables, forward overlap copies and a CRC32 pass | [Raw bytes and gzip](../harness/oracles/inflate.py) for 16 files, both batches and eight edge cases |
| [JSON](../workloads/atomic/jq) | 17 / 28 | Iterative parser, four-word tokens, decoded-string arena, fixed filters, ordered serialization | [jq](../harness/oracles/queries.py) runs on the whole document, including for the four-process projections; depth 512 uses a known compact fixture |
| [HTTP](../workloads/atomic/http) | 6 / 2 | Nonblocking epoll, 128 slots per process, 8 KiB input and 4 KiB output, 16-response batches, user code handles framing, routes and writes | [Wire transcript](../harness/oracles/http.py) at each worker count, including fragmented and invalid requests, slow reader and reuse-port distribution |
| [B+ tree](../workloads/atomic/btree) | 2 / 4 | 32 slots per page, two key widths, split before descent, borrow then merge, free list and root collapse | [Direct addressing](../workloads/atomic/btree/bench.py), ordered scans and seven folds over each trace |
| [BFS](../workloads/atomic/bfs) | 2 / 4 | CSR decode, queue/bitmap switching, scout thresholds 15 and 18, private frontiers and atomic discovery in four-thread mode | [FIFO traversal](../workloads/atomic/bfs/bench.py) checks whole distance histograms, including unreachable vertices |
| [Raster](../workloads/atomic/raster2d) | 1 / 2 | FP32 cubic subdivision, active edges, 4 × 4 coverage, 16 × 16 premultiplied tiles | [Integer Bernstein evaluation](../workloads/atomic/raster2d/bench.py) and full RGBA frame, including a translucent test scene |
| [CDCL](../workloads/atomic/cdcl-sat) | 3 / 3 | Two watches in a clause arena, first UIP, integer VSIDS heap, phase saving, restarts and stable compaction | [Clause and proof checker](../workloads/atomic/cdcl-sat/bench.py) validates two assignments and 788 RUP steps for UNSAT |
| [Wasm](../workloads/subsystems/mini-wasm) | 1 / 2 | Decode, validate, lower, link, interpret 172 MVP opcodes using explicit frames and a value stack | [Spec and V8](08-mini-wasm.md): 18,903 records, then fixed-clock CoreMark result plus full exported memory; no text parser |
| [SQL](../workloads/subsystems/mini-sql) | 1 / 2 | Build B+ indexes, parse and bind SQL, operate on 1,024-row batches, hash joins and grouping, top-N heap | [SQLite](09-mini-sql.md) executes the same supplied queries, checking 190 rows from SF 0.1 plus five operator cases |
| [Resolver](../workloads/subsystems/mini-uv) | 1 / 3 | Parse projected JSON, SemVer sets, PubGrub propagation, learning and backjumping, heap-ordered installation plan | [Independent PubGrub](10-mini-uv.md) with its own SemVer parser: exact output for 50 manifests, a boundary file and one malformed input |

## Application boundaries

Each directory has one implementation per language. Both Zig builds read
the same files. Per-language drivers only choose a workload, read files in
order and write output, or run the server. The timed file command includes
process creation, reading and writing, not just an inner loop. C++ uses
stdio and a value-initialized vector, Rust `fs::read` and locked stdout,
Zig `readFileAlloc` and a writer, Blood its filesystem and stdio effects.
Allocation, initialization, bounds checks and buffering need not cost the
same. In particular, short SAT commands are sensitive to startup costs.

| Workload | Files per language | C++ lines | Rust lines | Zig lines | Blood lines |
|---|---:|---:|---:|---:|---:|
| zlib | 1 | 196 | 282 | 234 | 208 |
| jq | 1 | 382 | 404 | 294 | 305 |
| http | 1 | 319 | 327 | 282 | 333 |
| btree | 1 | 276 | 333 | 287 | 305 |
| bfs | 1 | 166 | 207 | 186 | 139 |
| raster2d | 1 | 250 | 273 | 270 | 253 |
| cdcl-sat | 1 | 284 | 335 | 336 | 327 |
| mini-wasm | 8 | 1,830 | 2,222 | 1,673 | 1,589 |
| mini-sql | 6 | 862 | 1,204 | 862 | 879 |
| mini-uv | 7 | 661 | 846 | 698 | 631 |

Physical lines include comments, blank lines and headers, excluding the
generated driver, manifests, data and references. They describe source
organization, not complexity or effort. The same stage boundaries appear
in all four languages: Wasm separates binary, model, validation, loader,
script, machine and numeric code; SQL separates syntax, catalog, planning,
vectors and aggregation; the resolver separates index, ranges, solver,
trail, plan and lockfile. Each also has an entry module. C++ headers and
Blood package files are not separate translation units in the Rust sense.

- JSON's stack holds 512 levels in every build. C++ stores stack indexes
  as u32, the others use machine words. Token offsets on the tape remain
  32-bit values. The four-process cases use the same binary and four
  pre-split files, with one complete parser per process.
- BFS uses the current thread plus three threads per parallel level in
  C++, Rust and Zig. Blood dispatches through its task pool with width
  four. The cost of the chosen primitive is part of the result.
- HTTP uses Linux epoll through POSIX calls, Rust's `rustix` 1.1.6, Zig's
  `std.posix` and Blood's `std.sys.Net` / `std.sys.Poll`. The kernel assigns
  connections to listeners. Four workers need not receive the same number
  of connections, and health uses only **one** connection in both modes.
  The gate requires every listener to receive work in a separate multi-client
  check. A separate Linux syscall trace of all five combined development
  binaries confirmed SO_REUSEPORT on the listener and TCP_NODELAY on the
  accepted connection, including Blood's runtime-managed accept operation.
  These checks used one keep-alive and one closing request per server.
  The request parser and response writer are user code.
- SQL uses exact integer money and rates. AVG converts to binary64 for
  output. The resolver compares projected stable releases and allows just
  one version per package. The Wasm gate exercises binary modules; 430
  malformed quoted text assertions have no binary representation.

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
  It disables exceptions, RTTI and FP contraction. Rust forbids unsafe user
  code, uses ThinLTO through the release profile, and uses the default
  system allocator. Its release arithmetic can wrap.
- Zig links libc and passes `std.heap.c_allocator` in both modes. ReleaseSafe
  and ReleaseFast differ in enabled runtime checks. Blood's release build
  requests symbols for inspection. Its standard library and native task
  pool remain part of the executable. Safety tags describe user code,
  not a formal equivalence of safety properties.
- The harness records `ldd` lines and selected undefined allocation symbols
  from `nm -D`. System C++ allocation operators, malloc-family routines,
  aligned allocation and memory mappings can appear. These imports show
  what a binary can call, not how often it allocates. The dependency check
  rejects missing libraries and common compression, JSON, database, server
  and replacement allocator libraries.
- Each variant has a fresh build directory and its own application outputs.
  Build time covers compiler and link commands, not staging or inspection.
  The single-file edit changes an observable driver version and is verified
  by running both executables. C++ reuses unmodified objects, Cargo can
  reuse dependencies, and some compilers rebuild the application as a unit.
  These are one-off build observations, not medians of repeated cold builds.

## Reading the instruction evidence

The [inspection step](../harness/build.py) runs `objdump -dC` on the
unstripped clean executable. It keeps up to eight matching emitted symbols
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

### Additional checks on development binaries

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
