# Did the idiomatic Wasm interpreters execute the same steps?

All five instrumented builds produced **14,922,339 byte-for-byte matching
events** on the fixed CoreMark input. Each first emitted the expected
65,570 bytes, including the result and full exported memory, with exit
status zero and empty stderr.

The [opcode counts](wasm-opcodes.csv) cover 56 distinct opcodes. Selected
counts: 1,069,020 loads, 284,882 stores, 3,171,288 numeric operations,
150,710 selects and 34,952 direct calls. No indirect calls or memory
growth occurred in this trace. The separate [boundary fixture](../../../tests/wasm_edges.py)
exercises both. See [the specification](../../../SPEC/08-mini-wasm.md)
for the independent V8 output oracle and the full binary spec checks.

## Reproducing the trace

This is an untimed correctness check on macOS 14.4 arm64, not a Linux
build, profile or timing sample. Use a temporary export of the
[measured revision](https://github.com/Shomvel/lang-speed-bench/tree/43316d3d789d64cadabe8f345751bb1e6c438ffc).
From its root, apply the [diagnostic patch](wasm-trace.patch) before
generating the drivers:

```sh
git apply --directory=workloads/subsystems/mini-wasm /path/to/wasm-trace.patch
```

Generate each driver with its [plugin](../../../harness/plugins/) using only
`mini-wasm`. Use 64-bit builds: Clang 21.1.8 (C++20, `-O2`, FP contraction,
math errno, exceptions and RTTI off), Rust 1.94.1 (2021, `-O`), Zig 0.14.1
(`-lc`, ReleaseSafe and ReleaseFast from one driver), Blood 0.0.21
(`--release --symbols`, Clang 21.1.8). Decompress `coremark.mw.z` and
`coremark.expected.z` with zlib. Run `BIN mini-wasm run coremark.mw`
for each build, saving stdout separately.

## What to compare

After the ordinary output, each driver emits `MWTRACE1`, a little-endian
u64 rolling value, a little-endian u64 event count and one little-endian
u64 per event. Record each instruction after fetch and PC increment but
before executing it. Each field must fit before packing.

| Field | Bits, inclusive | Maximum observed |
|---|---|---:|
| Opcode | 0–7 | 186 |
| Incremented PC | 8–31 | 3,451 |
| Stack slots including locals | 32–51 | 72 |
| Frames | 52–63 | 6 |

Compare the output prefix with the V8 fixture. We decoded the C++ event
stream in Python and compared the other streams directly against it
in blocks of up to 65,536 events, including the final length. From
`h = 0`, the supplementary rolling check computes
`h = (h * 1000003 + opcode + 257 * pc + (slots << 32) + (frames << 40)) mod 2^64`.
Its final value was `941f2f118e5cd521`. This check shifts the frame count
by 40; the lossless event packing uses 52.

| Bytes | SHA-256 |
|---|---|
| Uncompressed input | `9b38ed692056be8f8d95d4c4e42c7068b28250be81572db667c57ff310dabe56` |
| Ordinary output | `a29385302be418fe92f9c170ba5d07eaad602cd3e0013ab04cf1c9ee5d7b3141` |
| Events only (119,378,712 bytes) | `2abd3b3d03814b00e40bc1dd7b18a833bcc892a2e7792ef6621a52fc71030a91` |

The event fields do not capture operand values, intermediate memory
contents or host instructions. This check covers one program and does
not establish equivalence on untested inputs.
