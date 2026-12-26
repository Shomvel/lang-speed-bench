# Aligned Native rules

One result table per run. The unit of comparison is the implementation, compiler
and runtime together, **not** a general ranking of languages. Never mix samples
from different guests. All published contenders run in one isolated, offline
Linux x86-64-v3 environment. Expose implementation differences, including
overflow checks; the safety tags are not formal guarantees.

| ID | User code | Release build |
|---|---|---|
| cpp | unchecked, baseline | clang++ -O3 -march=x86-64-v3 -flto=thin -fno-exceptions -fno-rtti -ffp-contract=off -fno-math-errno |
| rust | safe | forbid(unsafe_code), opt-level=3, target-cpu=x86-64-v3, lto=thin, codegen-units=1, panic=abort |
| zig-safe | safe | zig build -Doptimize=ReleaseSafe -Dcpu=x86_64_v3 |
| zig-fast | unchecked | zig build -Doptimize=ReleaseFast -Dcpu=x86_64_v3 |
| blood | safe | BLOOD_CPU=x86-64-v3 blood build --release --lto thin |

Rust's release arithmetic can wrap even in safe code. Zig Safe and Blood keep
overflow checks. Both Zig builds use exactly the same source. Use the pinned
environment, including the Rust and Clang LLVM major version. No native CPU
overrides, PGO, host-specific flags or output caches.

1. Freeze the algorithm family, asymptotic work, operation sequence, inputs
   and observable behavior. Preserve algorithmic parameters (fanout, batch
   size, worker count and safety limits). Express that work idiomatically:
   typed storage, generics, safe slices, static dispatch, error propagation,
   buffer ownership and input-derived reservations may differ. Keep safety
   checks in safe builds. No input-specific shortcuts, precomputed answers,
   JITs or changes to measured work. Report material implementation choices.
2. No FFI, intrinsic SIMD, assembly or library implementation of a measured
   operation. Reference libraries belong only to untimed validation.
3. Thin OS networking and readiness wrappers are allowed for HTTP. User code
   must parse, route, serialize and manage buffering and connections.
4. Use the system allocator (glibc; explicit C allocator in Zig). Record linked
   libraries, code sizes, command lines, compiler identities and input hashes.
   The unit of comparison is the whole stack (language implementation, compiler,
   and default release runtime, including Blood's default runtime allocator
   cache); do not pass allocator-disabling environment overrides unless running
   an isolated diagnostic outside the main standings.
5. Validate every variant before any score. Successful invocations must exit
   zero with empty stderr and byte-identical SHA-256 against an independent
   oracle. Any mismatch, missing sample or failed command invalidates the run.
   Negative fixtures must fail cleanly.

## Reproduction and review

See [the implementation alignment notes](alignment.md) for the full-suite
check counts, source layout, allocator details and limits of symbol analysis.

Use two discarded warmups and 15 or 25 measured rounds for five builds.
Pin serial jobs to CPU 2 and four-way jobs to 0–3; reserve 4–7 for the HTTP
client. Publish every measured sample, including outliers. Report median,
MAD and IQR, and compare with C++ as described below.
Keep profiling separate from timing. Never present a count of static instructions
as dynamic hardware events. Include both a clean release build and the rebuild
after the same observable, single-source driver change.

## Paired comparisons (paired-v4 / paired-v3 / paired-v2)

Version 4 (`paired-v4`) retains the exact `paired-v3` balanced Williams
schedule, compiler build plans (including Blood `--lto thin`), primary metrics,
ratio estimator, and per-CPU probe rules, while upgrading the benchmark suite
to **33 balanced timed cases and 111 independent checks** spanning 400+ real
public samples (see [SPEC/alignment.md](alignment.md)):

- **HTTP `tail` decoupling**: batch `p99_us` jitter marks the latency column
  via `latency_flags: ["tail"]` rather than withholding a stable throughput
  ratio; throughput stability remains governed by `split`, `spread`, `drift`,
  `probe`, `client`, and `load`. Single-connection `http/health/{1w,4w}` is
  retired from the main scored table while remaining verified in the HTTP wire
  protocol checks.
- **Zero sub-5 ms timed cases**: `jq` is consolidated from 17 cases (6 under
  5 ms) to 5 timed cases including a multi-file `jq/corpus-batch/compact/1t`;
  `cdcl-sat/3col60_5_9` is retained as a correctness-only check while the
  timed SAT suite expands to 100 real SAT Competition formulas (`crafted-40`,
  `industrial-40`, `unsat-20`).
- **Balanced multi-sample corpora**: `raster2d` expands to 4 cases (105 SVGs),
  `mini-wasm` to 4 cases (101 Wasm 1.0 MVP modules), `mini-sql` to 3 TPC-H
  SF 0.25 operator-family splits (`scan-agg`, `hash-join`, `string-join`),
  `mini-uv` to 3 cases (`crates-100`, `pypi-100`, `pypi-backtrack`), `bfs`
  adds a high-diameter planar `road-grid-1t`, and `btree` resizes to 4M-key
  traces (`ycsb4m-u64`, `ycsb4m-key16`).

Historical `paired-v1`, `paired-v2`, and `paired-v3` receipts remain verifiable
under their original oracle manifests (`harness/oracles/paired-v1.json`) and
rules.

Version 3 (`paired-v3`) retains the exact `paired-v2` balanced Williams
schedule, primary metrics, ratio estimator, probes, sensitivity flags and
98-check oracle contract, while enabling `--lto thin` on Blood (matching C++
`-flto=thin`, Rust `lto=thin`, and Zig single-unit release builds) and
applying symmetric idiomatic optimizations across all ten workloads (documented
in [alignment.md](alignment.md)). Historical `paired-v2` receipts remain
verifiable under their original non-LTO Blood build plan.

Version 2 retains the paired-v1 ordering, primary metrics and ratio estimator.
It extends the probe test, checks HTTP tail stability and treats very short
invocations as startup diagnostics. No existing raw run is relabelled.

Before timing, set the build order from the sorted variant IDs. In each
cycle of five rounds use offsets 0, +1, −1, +2, −2 modulo five, shifting
all IDs by one each round. Reverse each row on alternate cycles. Every
build appears once in each position per cycle; over two cycles every
ordered neighbor pair appears twice within rows. The last unpaired cycle
still balances positions. Validate the full order before reduction.

Use the median of **same-round** ratios (C++ time / candidate time, or
candidate throughput / C++ throughput). Keep both this distribution and
the ratio of independent medians in summary.json. Publish no speedup for
a comparison meeting any of these predeclared sensitivity checks:

- **split**: in either sorted primary series an adjacent jump of at least
  8% leaves at least a fifth of the samples on each side.
- **spread**: paired IQR is at least 10% of the paired median.
- **drift**: dividing the old ratio of medians by the paired median gives
  a value at least 0.05 away from one.
- **probe**: after every measured file command or HTTP throughput window,
  separately time one million dependent integer steps using thread CPU time.
  Start one process per worker CPU (2 for one lane, 0–3 concurrently for
  four) and check its result. For HTTP, do this after server shutdown and
  before the separate latency run. Save all values in `probe_cpus_ns` and
  their median in `probe_ns`. For **each CPU** check the two builds separately
  and the same CPU pooled across the two builds. Flag a central split as
  above, P80/P20 − 1 ≥ 8%, **or** IQR/median ≥ 5%. Percentiles use linear
  interpolation at (n − 1)p, including the observed endpoints. A continuous
  change can trip the last two tests without a single large step. This is
  a speed indicator, not a clock frequency measurement or a time correction.
- **tail**: in either HTTP series the separately measured batch p99s have a
  central split, P80/P20 − 1 ≥ 20%, or IQR/median ≥ 10%. In `paired-v4`, `tail`
  is recorded in `latency_flags` and marks the p99 latency column without
  withholding a stable throughput ratio; in `paired-v2` and `paired-v3`, it
  withholds the throughput ratio as well.
- **startup**: the median full file invocation on either side is below 5 ms.
  Report process times only. This covers short SAT and JSON commands alike;
  it does not estimate or subtract any particular loader cost.
- **client**: in either pipelined HTTP series the client uses a median
  of at least 3.6 of its four cores. Below this threshold, scheduling,
  connection distribution and the loopback stack can still limit rates.
- **load**: in either pipelined HTTP series, median server CPU use is
  below 95% of the worker budget (0.95 or 3.8 cores). Account for the
  full server lifetime, divided by client wall time. Health is deliberately
  single-connection and exempt from both HTTP capacity checks.

These are diagnostics, not significance tests or proof of throttling.
Flagged comparisons retain raw samples, medians, spreads and reasons;
do not trim slow observations or retry individual variants to rescue a
score. A rerun is a new experiment. Historical receipts without this
policy retain their original rotation and ratio-of-medians semantics.

### Paired comparisons (paired-v1)

The [frozen v1 contract](https://github.com/Shomvel/lang-speed-bench/blob/e4a77dbfbab0a2c6fed03d8b00a4c2a6f1bd8525/SPEC/rules.md)
used only the split test for serial file probes. It had no worker probes
for HTTP or four-core commands, no `tail` or `startup` flag, and five
unwarmed BFS diagnostic rounds. The verifier replays those receipts using
the original rules; the v1 oracle manifest still covers exactly the same
98 independent checks and 36 timed invocations for v2.

## Release build budget

Use exactly CPUs 0–7 for all builds. Measure a clean application build and
then the observable driver edit, one variant at a time. Compile independent
C++ translation units with up to eight concurrent processes; collect every
success before linking. Rebuild only the driver and relink on edit. Cargo,
Zig and Blood choose their own job schedules within the same CPU budget.
Measure staging and inspection outside both clocks.

Do not request DWARF. Zig uses `.strip = true`, Blood omits `--symbols`,
and C++ and Rust use their release defaults. Reject measured ELFs with
nonzero `.debug_*` or `.zdebug_*` bytes. Ordinary linker symbol tables may
remain. Disassemble the actual measured ELF; missing symbols are unavailable,
not zero-sized functions. Never attribute code from a different symbols-on
build to that executable.

## What a sample includes

For the full suite, a small [Linux launcher](../harness/account.c) starts
the monotonic clock immediately before the first fork and stops it after
reaping the final worker. This includes process startup, input reads,
parsing, execution, output to /dev/null and teardown. Affinity, argument
order and per-process thread budgets match the byte checks. The launcher
itself runs on 4–7. Linux wait4 includes the short pre-exec footprint, so
fork from this launcher instead of the much larger Python driver. Record
worker peaks and their sum in KiB. A sum of peaks is not the simultaneous
RSS of a process group. HTTP server peaks come from VmHWM before shutdown;
the HTTP client is excluded. Earlier pilot receipts used a polling sampler
and are not comparable for memory or short-command launch costs.

Profiles of file workloads count one additional invocation per build and
case, with affinity set before starting perf. Sum the events from concurrent
JSON shards. HTTP profiles attach to server PIDs and save the matching
request count in `env.json` under `profile_loads`. Never divide those counts
by a different run's requests. Hardware events depend on the host; a missing
counter is unavailable, not zero. Static extracts cover matching emitted
symbols; function inlining and outlining affect which code they include.

PR authors should list:

- workload and frozen contract affected, equivalent changes in all languages,
  any unavoidable implementation differences;
- source/input revisions and hashes, new independent correctness cases and errors;
- allocator, dependency, instruction-set and disassembly evidence;
- sandbox image, resource and collection receipts, samples, and any limitations.
