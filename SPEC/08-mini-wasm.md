# 08 · WebAssembly 1.0 interpreter

[Implementation references](../workloads/subsystems/mini-wasm/REFERENCES.md)

Each implementation reads the same binary script. It decodes and validates
modules, lowers function bodies to instructions, links imports and interprets
the result. No engine, assembler, JIT or host function runs in the benchmark.
The decoder checks section order and lengths, LEB widths, UTF-8 names and
indices. The validator tracks operand and control stacks, including unreachable
code and branch result types. It resolves labels, jump tables, function and
global references in the same pass. Invalid modules take precedence over
unresolved imports. Active segments are checked before updating shared storage.

The interpreter implements the 172 MVP opcodes. It uses explicit frames, a
flat stack for locals and operands, little-endian bounds-checked memory,
indirect-call signature checks and wrapping integers. Numeric instructions use
IEEE round-to-nearest-even. Arithmetic NaNs are canonical; sign, absolute
value, copy-sign and bit reinterpretation operate on raw bits. Resource limits
are 1,024 frames, 262,144 stack slots, 65,536 parameters plus locals per
function, 1,048,576 table slots, a 256 MiB byte arena and 500 million lowered
instructions per invocation. A failed memory growth returns -1.
The arena and table limits apply between script resets. A rejected module
does not publish exports; storage already allocated while loading it still
counts toward these limits until reset. The timed script stops on any error.
Use idiomatic dispatch and stack operations. Math-library errno is not an
observable Wasm result; this does not permit fast math, reassociation or FMA.

## Cases

* **spec** (untimed gate): the 73 top-level scripts of
  [WebAssembly/spec wg-1.0](https://github.com/WebAssembly/spec/tree/977f97014c962f7bd1291fcc6d28b41a924882bf/test/core).
  WABT translates the scripts; expected results come directly from their
  assertions. The fixture exercises 780 successful modules, 989 invalid
  modules, 661 malformed binaries, 95 link failures, 2 failing starts, 15,788
  return assertions, 458 traps, 15 exhaustion checks, 42 bare actions and 10
  registrations. An ordinary module supplies the spectest imports for each
  script. This yields 18,903 status/value records including the 73 host loads.
  The 430 malformed *quoted WAT text* assertions test a text parser and have
  no binary module for this VM. Two scripts contain only such assertions.
* **coremark** (timed): load the unmodified
  [MVP module](https://github.com/wasm3/wasm3/blob/7b1a9756b31f73cbe39440b9c0ad4484b0f0b536/test/wasi/coremark/coremark-minimal.wasm),
  SHA-256 `77da1d88a16d432a6c74d3e60d1e239003f2adc1e50b31125507bb8e175af05a`.
  An ordinary imported clock module returns 0, 25,000, 50,000, … milliseconds
  to fix the work performed. Compare both module loads, the f32 result and
  every byte of exported memory (65,570 bytes of output) with an independent
  Node/V8 run. Report interpreter elapsed time only, never a CoreMark® score.
* **polybench-30**, **algorithms-45** and **systems-25** (timed separately):
  30 PolyBench/C kernels, 45 LLVM test-suite algorithms and 25 systems kernels
  from Sightglass and the LLVM test suite, including MiBench. Each bundle
  resets the store between modules. For each of the 100 import-free MVP
  modules, compare the load status and the `run()` result against the expected
  records (20 bytes per module). Node 22/V8 supplies the 32-bit checksum;
  these cases do not export a memory snapshot.

## Script format

All envelope integers are little-endian. A blob is a u32 length followed by
bytes. After the four-byte magic `MW1\0`, each command starts with a byte:

| Tag | Payload | Action |
|---|---|---|
| 0 | none | Reset store and module numbering |
| 1 | blob | Load binary, assign next zero-based ID even on failure |
| 2 | u32 ID, UTF-8 blob | Register module as import provider |
| 3 / 6 | u32 ID, UTF-8 blob, u32 count, arguments | Invoke export; tag 6 discards result |
| 4 | u32 ID, UTF-8 blob | Read exported global |
| 5 | u32 ID, UTF-8 blob | Emit exported memory as a blob |

Arguments are a Wasm scalar type byte and u64 bits, zero-extended for 32-bit
types. Tags 1, 3, 4 and 6 emit a status byte (0 success, 1 invalid/malformed,
2 link error, 3 trap, 4 exhaustion), a type byte and u64 bits. Absent values
are all zero. In `run` mode nonzero statuses fail immediately; `spec` mode
records them. Malformed envelopes fail in either mode.

## Reproduction and attribution

Offline preparation decompresses and verifies five script/answer pairs against the
SHA-256 locks in [bench.py](../workloads/subsystems/mini-wasm/bench.py).
To regenerate fixtures, put WABT 1.0.41 and Node.js 22 on PATH and run the
following from the repository root with network access:

* `python3 workloads/subsystems/mini-wasm/rebuild.py` rebuilds `spec` and
  `coremark`. It checks both upstream downloads and normalizes legacy NaN
  assertion syntax before conversion.
* `python3 workloads/subsystems/mini-wasm/build_corpus.py --src-cache CACHE --clang CLANG --wasi-sdk-bin SDK_BIN`
  rebuilds the three bundles. Supply a source cache directory, a Clang
  executable with wasm32 support and a WASI SDK bin directory with `wasm-ld`.
  The [builder](../workloads/subsystems/mini-wasm/build_corpus.py) pins the
  source revisions, sets kernel sizes, links a deterministic C runtime and
  runs `wasm-validate` before collecting V8 results.

Compare the printed uncompressed hashes with the locks.

For a separate, untimed regression, install WABT 1.0.41 and run
[`python3 -B tests/wasm_edges.py BIN [BIN ...]`](../tests/wasm_edges.py)
from the repository root. This generates two live instances locally. It
checks all 23 scalar loads and stores, unaligned and end-of-page accesses,
growth with a neighboring memory, branch tables, indirect calls, traps
and the 1,024-frame boundary. The Python reference constructs the expected
249 calls and four whole-memory snapshots independently. The test checks
the locked fixture digests, compares every output byte in `spec` mode and
requires an empty output and exit status 2 on the first trap in `run` mode.
It is separate from the five cases per build in the measured suite.

The [untimed CoreMark trace](../results/diagnostics/paired-v2/traces/)
compares decoded opcodes, program counters, stack heights and frame depths
across all five builds. The 14,922,339-event stream matches the [v1
digest](../results/diagnostics/implementation/wasm-trace.md). These are
interpreter steps, including 1,069,020 loads and 284,882 stores, not
retired host instructions.

The transformed WebAssembly test data and CoreMark module are distributed
under the [Apache License 2.0](../workloads/subsystems/mini-wasm/WebAssembly.LICENSE).
CoreMark® is a registered trademark of the Embedded Microprocessor Benchmark
Consortium (EEMBC); copyright 2018 EEMBC, original author Shay Gal-on.
See [upstream](https://github.com/eembc/coremark) and the
[WebAssembly port](https://github.com/wasm3/wasm-coremark).
