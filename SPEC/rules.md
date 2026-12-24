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
| blood | safe | BLOOD_CPU=x86-64-v3 blood build --release |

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

## Paired comparisons (paired-v1)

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
- **probe**: the split test fires on either build's core-speed probes or
  on the two series pooled together.
  After every scored serial file invocation a separate process on CPU 2 times
  one million dependent integer steps with thread CPU time. The harness
  checks its output. This is a speed indicator, not a direct measurement
  of clock frequency. Guest frequency controls need not be available.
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
