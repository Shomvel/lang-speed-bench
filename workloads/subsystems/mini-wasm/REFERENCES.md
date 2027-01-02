# mini-wasm — implementation references

The [frozen contract](../../../SPEC/08-mini-wasm.md) requires each implementation to decode, validate, lower, link and interpret the same WebAssembly 1.0 scripts with explicit frames, checked memory and no external engine or JIT.

## Upstream examples

These revisions illustrate design choices. Similarity does not establish
that this code descends from any of them or predict its running time.

| Source | What to compare | Boundary |
|---|---|---|
| WAMR classic 2.4.6 · [`wasm_interp_call_func_bytecode`](https://github.com/wasm-micro-runtime/wasm-micro-runtime/blob/0fa421193212b3fb45c7f59ec53662cc2851fcc7/core/iwasm/interpreter/wasm_interp_classic.c#L1561-L1595) | The interpreter keeps the instruction, locals and operand pointers in local variables. [`SYNC_ALL_TO_FRAME` and `UPDATE_ALL_FROM_FRAME`](https://github.com/wasm-micro-runtime/wasm-micro-runtime/blob/0fa421193212b3fb45c7f59ec53662cc2851fcc7/core/iwasm/interpreter/wasm_interp_classic.c#L635-L647) show how state moves between the loop and the frame. | WAMR uses pointers into bytecode and stack cells. Here the PC indexes lowered records and a frame stores a stack base. |
| WABT 1.0.41 · [`BinaryReaderInterp::OnBrTableExpr`](https://github.com/WebAssembly/wabt/blob/03a00a1334e6121fb0cce4fccbd6bb109b68acaa/src/interp/binary-reader-interp.cc#L1181-L1213) | Validate each target and determine which stack values survive a branch. | WABT emits fixed-size drop/keep and catch-drop instructions for non-default entries. This VM uses a jump table of label IDs and restores the height at dispatch. |
| tinywasm 0.11.0 · [`I32Add` and `I32DivS`](https://github.com/explodingcamera/tinywasm/blob/fa7b34fb0ad7fe8afa7e78af712a40c209923eb2/crates/tinywasm/src/interpreter/executor/instructions.rs#L242-L263) | Contrast wrapping addition with the fallible division path in `exec_op!`. | tinywasm also has [`AddConst32` and `I32Add3`](https://github.com/explodingcamera/tinywasm/blob/fa7b34fb0ad7fe8afa7e78af712a40c209923eb2/crates/tinywasm/src/interpreter/executor/instructions.rs#L111-L123) handlers. Here i32 addition runs in the main loop and i32 division goes through `wasm_numeric`. |
| zware · [`VirtualMachine.br_table`](https://github.com/malcolmstill/zware/blob/83842277031abf5e934e72f2122da55ec6fa68c8/src/instance/vm.zig#L232-L241) and [`branch`](https://github.com/malcolmstill/zware/blob/83842277031abf5e934e72f2122da55ec6fa68c8/src/instance/vm.zig#L2510-L2523) | Select a default branch for an out-of-range index, then preserve results while unwinding the operand stack. | zware pops runtime labels and copies a result range. Here the default occupies the last table slot and a branch keeps at most one MVP result. |

## In this repository

[C++](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/cpp/machine.cpp#L8-L12),
[Rust](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/rust/machine.rs#L3-L6) and
[Zig](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/zig/machine.zig#L14-L19)
assert sizes of 16, 12, 12 and 20 bytes for `Instruction`, `Frame`, `Label`
and `Function` respectively. Blood declares the corresponding
[`Instruction`, `Label` and `Frame`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/blood/model.blood#L68-L97)
and [`Function`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/blood/model.blood#L23-L30)
fields without those size assertions.

All four loops keep the active PC, locals base and memory bounds at hand.
In C++, [`wasm_execute`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/cpp/machine.cpp#L100-L131)
fetches one [`Instruction`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/cpp/model.hpp#L67-L92)
per unit of fuel. [Branch handling](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/cpp/machine.cpp#L141-L154)
uses the selected label's height, result flag and destination. The loop
refreshes the active memory view on [calls and returns](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/cpp/machine.cpp#L155-L194)
and after [`memory.grow`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/cpp/machine.cpp#L283-L289).

| Language | Source | Implementation choice |
|---|---|---|
| C++ | [`load_mem` and `store_mem`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/cpp/machine.cpp#L36-L58) | Check the guest range against a span, then use fixed-width `memcpy` for unaligned accesses. Loads extend the value into the address slot. The byte order assumes a little-endian host. |
| Rust | [`load_le` and `store_le`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/rust/machine.rs#L42-L55) · [`wasm_execute`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/rust/machine.rs#L238-L261) | Request a fixed-width slice with `get` or `get_mut`. A missing load range returns trap status 3; success replaces `last_mut()` using `from_le_bytes` or explicit sign extension. |
| Zig | [`load_mem`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/zig/machine.zig#L43-L57) · [`wasm_execute`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/zig/machine.zig#L400-L447) | Choose load width and extension at compile time with `std.mem.readInt`. The loop uses `@clz`, `@popCount`, wrapping `+%` and a shift count truncated to `u5` for i32. |
| Blood | [`wasm_execute`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/blood/machine.blood#L32-L60) · [scalar loads](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/blood/machine.blood#L157-L175) | Keep a byte offset and length rather than a memory slice. Check the effective address against that length before adding the arena offset and reading with `std.bytes.load_u32_le` or `load_u64_le`. |

For example, the [numeric fallback](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/cpp/machine.cpp#L567-L573)
turns a zero result type into a trap; [signed division](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/cpp/numeric.cpp#L168-L179)
can produce one for division by zero or signed overflow. Memory export is a
separate script operation: Zig uses [`ArrayListUnmanaged`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/zig/model.zig#L1-L3) and [appends a whole slice](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-wasm/zig/script.zig#L101-L106)
after emitting its length.

## Checks and evidence

- **Correctness.** [`bench.py`](bench.py) verifies the script and answer hashes.
  The untimed `spec` case has 18,903 status/value records. [`rebuild.py`](rebuild.py)
  uses Node/V8 for the CoreMark f32 result and exported memory;
  [`build_corpus.py`](build_corpus.py) records V8 checksums for the other
  100 modules in three timed bundles. [`wasm_edges.py`](../../../tests/wasm_edges.py)
  separately covers indirect calls, memory growth, traps and unaligned accesses.
- **Historical experiment.** The [untimed CoreMark traces](../../../results/diagnostics/paired-v2/traces/README.md)
  matched across five builds: 14,922,339 interpreter events each. These
  record opcode, PC, stack height and frame depth, not host instructions.
  That input exercised neither indirect calls nor memory growth.
- **Measurement limits.** The [case timings](../../../README.md) include the
  whole interpreter workload. They do not isolate the cost of caching,
  dispatch or in-place loads. The source alone cannot establish how many
  bounds checks or stack spills a compiler emitted.
