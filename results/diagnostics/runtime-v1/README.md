# Work alignment in runtime-v1

These are untimed checks on temporary copies of
[`c9513a7`](https://github.com/Shomvel/lang-speed-bench/tree/c9513a71778aa9937282054a6cb81cf96e490c07).
The patches add event records **after** the ordinary output. No trace hook,
trace buffer or event digest is part of the scored programs. The references
are the [paired-v2 native traces](../paired-v2/traces/).

From a full clone, with Python 3.12+, Git, Go 1.25.4, JDK 25.0.1, Node
22.21.1 and Bun 1.3.11 on PATH:

```sh
python3 -B results/diagnostics/runtime-v1/replay.py
```

Pass `mini-wasm` or `btree` to check just one workload. The script exports
the pinned Git revision, applies the patches, builds the five configurations
with their own drivers and removes all temporary files. The original
diagnostics ran on macOS arm64, with the x86-only Go target omitted. No
network, Linux sandbox or unpublished data is required.

| Check | Observed across Go, Java, Node, Bun and Bun standalone |
|---|---|
| Wasm spec | 18,903 status/value records per build; all 172 MVP opcodes seen by the decoder |
| Wasm CoreMark | 65,570 ordinary output bytes and 14,922,339 matching 8-byte events per build; 56 opcodes executed |
| B+ tree | 18 inputs × 2 key widths × 5 builds = 180 successful commands; 3,305,855 matching 16-byte events counting each input once |

The [Wasm patch](wasm-trace.patch) marks opcodes at decode and records
opcode, incremented program counter, stack height and frame depth after
fetch, before dispatch. It maps function-local PCs to the shared code
address space in load order. The CoreMark bytes match across all five
builds and their SHA-256 is
`2abd3b3d03814b00e40bc1dd7b18a833bcc892a2e7792ef6621a52fc71030a91`.
The [per-opcode counts](../implementation/wasm-opcodes.csv) also match.
The trace does not contain operand values or intermediate memory states.

The [B+ tree patch](btree-trace.patch) uses the existing
[20 tags and payloads](../implementation/btree-structure.md). For each
input, both key widths produce the independent oracle's 56 bytes and
the ten event streams match byte for byte. The check compares their
hashes and tag counts against [the native CSV](../implementation/btree-structure.csv),
including 3,605 splits, 1,283 merges and 2,279,206 values folded by scans
across the 18 inputs. These tests cover up to 12,000 initial keys, not the
timed ten-million-key data. They compare returned search slots, not
the number of comparisons made inside binary search.
