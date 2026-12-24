# What the release compilers changed

> **Scope note:** [codegen.json](codegen.json), [sections.json](sections.json)
> and [blood-paths.txt](blood-paths.txt) record static release disassembly
> for the intermediate revision [2e12c63](https://github.com/Shomvel/lang-speed-bench/tree/2e12c630612647814259f7d31ea9758958f1dd55)
> before [8fc3e56](https://github.com/Shomvel/lang-speed-bench/tree/8fc3e56d0574d5d8de476f74bd2f0a7b0447dd41)
> reverted C++-only micro-tuning (`jq` forced inlining and local cursors,
> `bfs`/`cdcl-sat` raw `.data()` hoists, `mini-sql` `unique_ptr<Id[]>`,
> `mini-uv` hand-unrolled `semver.hpp`), restored Rust `vec![0; n]` in
> inflate, and aligned Blood (`raster2d` row slicing, `mini-wasm` cached
> frame with jump-table dispatch, `btree` merge slice copy). The paired
> A/B archive (`collection.json`, `samples.jsonl`, `profiles.csv`) and the
> scored 25-round run measure `8fc3e56`.

[Address data and selected instructions](codegen.json) compare independent
release builds of [A](https://github.com/Shomvel/lang-speed-bench/tree/e4a77dbfbab0a2c6fed03d8b00a4c2a6f1bd8525) and
[B (intermediate)](https://github.com/Shomvel/lang-speed-bench/tree/2e12c630612647814259f7d31ea9758958f1dd55). These are **static** observations
in the locked Linux x86-64-v3 image. They do not count dynamic calls.
The local symbols marked `symtab` are ordinary symbol-table bytes, not
DWARF. We did not use the timings or substitute names from a build made
with different symbol settings.

| Path | A | B |
|---|---|---|
| Rust B+ tree, 16-byte key | `cmove` selects the next index at 0x269de. | `cmove` at 0x26c95 combines two comparison results. `test; je` at 0x26c99 determines which boundary to update. LLVM still selects indices with `cmova/cmovbe` in the u64 insertion descent. |
| C++ BFS, top-down | On a continuing, already-marked edge the loop at 0x10225 has 13 instructions, eight memory loads. A worker calls the semaphore's spin routine. | At 0xfd86, seven instructions and only two loads (neighbor, mark). The worker calls condition-variable wait and notify. This does not imply that every edge follows this path. |
| C++ and Rust raster blend | Four separate scalar shifts for division in each blend. | The sequences at 0x1243a and 0x1f07f widen four bytes with `vpmovzxbd`, multiply packed channels and store one RGBA pixel with `vmovd`. This is SIMD within a pixel. |
| jq token push | Four call sites in each of C++ and Rust. The C++ tape code had eight calls to range insertion and one to `strlen`. | Neither build has an outlined token push. The reservation helper is on the cold path. No range insertion or `strlen` calls remain in the selected C++ JSON routines. |
| C++ resolver | `Index::link` had two `memchr`, four `memset` and four out-of-range throw sites. | Those sites are gone. One `memcmp` and one `bcmp` site remain for variable-length comparisons. |
| Rust HTTP | The response routine called `Client::quoted` twice. | Constant lengths expose both strings to the optimizer. Immediate byte stores now spell the complete JSON body. The source still serializes on every request. |

## Blood dispatch

Both versions already have separate jump targets for local.set (33) and
local.tee (34), even though A groups them in source and shares a writeback
path. The table is evidence against attributing a change in branch misses
to a formerly single target. The confirmed change is for memory operations:
all 23 table entries for 40–62 previously shared the numeric default,
which then tested `opcode - 40 <= 22`. They now jump directly to 0x1dbf9
and the default is at 0x1dcea. In the [instrumented execution](traces/),
loads and stores account for 1,353,902 of 14,922,339 events (9.07%).
Another 3,171,288 [events](../implementation/wasm-opcodes.csv) have
opcodes above 68 and also went through A's default. This gives 4,525,190
visits to the old guard, including arithmetic as well as memory accesses.

The [selected instruction paths](blood-paths.txt) come from the two
release ELFs used for the A/B measurements. A fetches the frame base and
function ID along with the PC. B advances the PC through a short borrow
and checks for overflow before reading the instruction. It reloads and
checks the frame index when it needs the base or function ID. For example,
see the compare at 0x1df1a in local.get. Count the instructions in
`fetch_and_table`, the selected handler, then `loop_tail`:

| Successful path, no stack growth | A | B |
|---|---:|---:|
| local.get | 26 + 14 + 8 = 48 | 27 + 19 + 8 = 54 |
| local.set | 26 + 14 + 8 = 48 | 27 + 19 + 8 = 54 |
| local.tee | 26 + 13 + 8 = 47 | 27 + 16 + 8 = 51 |

Removing the old guard and copying less frame data did not shorten these
paths. Static path lengths do not measure cycles, branch misses or the
frequency of reallocation. See the [separate profiles](profiles.csv).

Inspect the clean pre-edit ELF with `objdump -dC --no-show-raw-insn`,
`readelf -SW` and `nm -D --undefined-only`. The C++ JSON counts include
`bench_jq` and `json_tape::` functions; Rust uses `bench_http::jq::`
and inlines some code into the driver. Follow the actual branch targets,
not just counts of `cmov` mnemonics. Addresses in the JSON are hexadecimal.

The Blood jump tables were decoded in a separate release rebuild of each
revision. Its whole .text matched the corresponding correctness-gate
build byte for byte. The B executable also matched in full; A's full
debug-bearing ELF hash differed. The table and target fields refer to
the specified dispatch ELFs. At the indirect jump, read the 69 signed
little-endian 32-bit offsets starting at the table base in .rodata.
Add the base address to each offset to recover the target for opcodes
0 through 68. The JSON includes both the absolute targets and a digest
of the original offset bytes. Stripped B was read directly.

Both Blood dispatch ELFs match the [A/B run](collection.json) in full,
as do both C++ builds and all five B builds in the static inspection.
For A, Blood and both Zig inspection builds have matching .text but
different full hashes. A's Rust build differs in 79 of 458,207 .text bytes:
49 RIP-relative `lea` displacements. All 113,794 disassembly addresses
match. The instructions shown for the 16-byte search agree exactly.

## Build settings can change executable code

In a separate section check with **A's workloads and drivers on both
sides**, turning on `.strip = true` for Zig Fast changed .text from
341,627 to 185,769 bytes. Dropping Blood's `--symbols` kept .text at
577,952 bytes but changed its digest. The [section check](sections.json)
includes the exact source and tool locks for this comparison. These are
not timings. A → B changes include both implementation and build-setting
effects. A symbols-on rebuild cannot stand in for the measured binary.
