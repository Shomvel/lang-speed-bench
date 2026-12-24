# Untimed traces after the fairness fixes

The [candidate](https://github.com/Shomvel/lang-speed-bench/tree/2e12c630612647814259f7d31ea9758958f1dd55)
produced the same CoreMark and B+ tree event streams across C++, Rust,
Blood, Zig ReleaseSafe and Zig ReleaseFast. We compared raw bytes within
this run. Every ordinary output matched its independent oracle; all 185
invocations exited zero with empty stderr.

| Workload | Candidate | Comparison with [v1](https://github.com/Shomvel/lang-speed-bench/tree/43316d3d789d64cadabe8f345751bb1e6c438ffc) |
|---|---|---|
| CoreMark | 14,922,339 events per build, 65,570 ordinary output bytes | All 56 opcode counts, 228 checkpoints, complete event and output hashes match |
| B+ tree | 18 inputs × 2 key widths × 5 builds, 3,305,855 events counting each distinct input once | All 18 case summaries including 180 observations match; the retained collapse stream matches byte for byte |

The regenerated CSVs are byte-identical to [wasm-opcodes.csv](https://github.com/Shomvel/lang-speed-bench/blob/e4a77dbfbab0a2c6fed03d8b00a4c2a6f1bd8525/results/diagnostics/implementation/wasm-opcodes.csv)
and [btree-structure.csv](https://github.com/Shomvel/lang-speed-bench/blob/e4a77dbfbab0a2c6fed03d8b00a4c2a6f1bd8525/results/diagnostics/implementation/btree-structure.csv).
The v1 comparison uses archived digests wherever raw streams were not
retained. The [summary](trace-summary.json) records source trees, tool
and binary digests, event counts, and hashes of the patches and both CSVs.

The [Wasm patch](wasm-trace.patch) records opcode, incremented PC,
stack slots and frame count after fetch and before dispatch. Blood now
increments the PC inside the fetch helper. The observed memory operations
are 1,069,020 loads and 284,882 stores. There are no indirect calls or
memory growth in this input. The [B+ tree patch](btree-trace.patch)
records Rust's returned binary search slot, and records each Blood scan
value inside the new slice helper. The 20 event tags and payloads retain
the [v1 encoding](https://github.com/Shomvel/lang-speed-bench/blob/e4a77dbfbab0a2c6fed03d8b00a4c2a6f1bd8525/results/diagnostics/implementation/btree-structure.md).
The tests cover up to 12,000 initial keys. They do not measure internal
binary search probes, intermediate operand values, host instructions or
performance.

## Replay

Use macOS arm64, Python 3.14.6 and the tool binaries identified in the
summary on PATH: Clang and Clang++ 21.1.8, rustc 1.94.1, Blood 0.0.21
with the matching standard library, and Zig 0.14.1. Run from a writable
scratch directory. The local repository must contain the candidate commit.

```sh
python3 -B /path/to/replay.py /path/to/lang-speed-bench
```

Keep [replay.py](replay.py), the two patches and the summary together.
The script extracts a temporary Git snapshot, reads the frozen CSVs from
that commit, checks tool and input fingerprints, applies both patches,
and builds each workload separately. It verifies raw candidate streams
against each other, verifies the event digests and counts against the
published references, and removes its scratch files. It requires no
network or private receipt files. Instrumented executable hashes are
provenance only; local paths may change them on rebuild.
