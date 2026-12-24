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

Use two discarded warmups and 15 or 25 measured rotations. Pin serial jobs to
CPU 2 and four-way jobs to 0–3; reserve 4–7 for wrk. Publish every measured
sample, including outliers. Report median, MAD, IQR and directionally consistent
speedups vs C++ (time baseline/candidate, throughput candidate/baseline).
Keep profiling separate from timing. Never present a count of static instructions
as dynamic hardware events. Include both a clean release build and the rebuild
after the same observable, single-source driver change.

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
