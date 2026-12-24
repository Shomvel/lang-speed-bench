# Aligned Native rules

One result table per run. The unit of comparison is the implementation, compiler
and runtime together, **not** a general ranking of languages. Never mix samples
from different guests. All published contenders run in one isolated, offline
Linux x86-64-v3 environment. Expose implementation differences, including
overflow checks; the safety tags are not formal guarantees.

| ID | User code | Release build |
|---|---|---|
| cpp | unchecked, baseline | clang++ -O3 -march=x86-64-v3 -flto=thin -fno-exceptions -fno-rtti -ffp-contract=off |
| rust | safe | forbid(unsafe_code), opt-level=3, target-cpu=x86-64-v3, lto=thin, codegen-units=1, panic=abort |
| zig-safe | safe | zig build -Doptimize=ReleaseSafe -Dcpu=x86_64_v3 |
| zig-fast | unchecked | zig build -Doptimize=ReleaseFast -Dcpu=x86_64_v3 |
| blood | safe | BLOOD_CPU=x86-64-v3 blood build --release |

Rust's release arithmetic can wrap even in safe code. Zig Safe and Blood keep
overflow checks. Both Zig builds use exactly the same source. Use the pinned
environment, including the Rust and Clang LLVM major version. No native CPU
overrides, PGO, host-specific flags or output caches.

1. Each workload specification freezes algorithms, layouts, capacities and
   observable behavior. Explain unavoidable differences in the change.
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

Use two discarded warmups and 15 or 25 measured rotations. Pin serial jobs to
CPU 2 and four-way jobs to 0–3; reserve 4–7 for wrk. Publish every measured
sample, including outliers. Report median, MAD, IQR and directionally consistent
speedups vs C++ (time baseline/candidate, throughput candidate/baseline).
Keep profiling separate from timing. Never present a count of static instructions
as dynamic hardware events. Include both a clean release build and the rebuild
after the same observable, single-source driver change.

PR authors should list:

- workload and frozen contract affected, equivalent changes in all languages,
  any unavoidable implementation differences;
- source/input revisions and hashes, new independent correctness cases and errors;
- allocator, dependency, instruction-set and disassembly evidence;
- sandbox image, resource and collection receipts, samples, and any limitations.
