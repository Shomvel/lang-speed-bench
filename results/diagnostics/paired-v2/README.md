# What changed between the two releases

In one offline Linux x86-64-v3 guest we built both [A · e4a77db](https://github.com/Shomvel/lang-speed-bench/tree/e4a77dbfbab0a2c6fed03d8b00a4c2a6f1bd8525)
and [B · 8fc3e56](https://github.com/Shomvel/lang-speed-bench/tree/8fc3e56d0574d5d8de476f74bd2f0a7b0447dd41).
Each of the ten executables passed 98 checks, including 26 expected
rejections. We matched **all 36 cases** by input bytes, worker count and
expected output, including JSON shards and both sizes of HTTP messages.
Both sides used B’s accounting launcher and HTTP client. This isolates
the comparison from the change to client warmups and CPU placement.

This is a **within-build diagnostic**, separate from the scored run.
A change includes the source edits and release settings together. B
uses the same algorithms and safety modes as A. Rebuilding with different
symbol settings alone can change [executable code](codegen.md#build-settings-can-change-executable-code).
The profiles and the timings are from distinct invocations.

## Changes by case

The table shows selected cases across all ten workloads. The chart covers
all 180 combinations. For file commands, a negative time change means
less elapsed time; for HTTP, a positive rate change means more requests/s.
The two displayed medians are independent. For the paired column compute
`B / A − 1` **within each adjacent pair**, then take the median and
show the range of all four changes. These are observations on one guest,
not confidence intervals or speed ratios against C++.

Of 180 blocks, **108** had changes in both directions, **31** had a
file median under 5 ms on at least one side and **11** had a CPU gap.
Labels can overlap. A CPU gap means that, on the same worker CPU in
one pair, the slower probe took at least 1.08 times the faster one.
This is a diagnostic for four pairs, distinct from the [25-round
rules](../../../SPEC/rules.md#paired-comparisons-paired-v2). Unmarked
cells can still be noisy.

| Case | Build | A → B, ms or req/s | Paired change (min to max) | Instructions | Caution |
|---|---|---:|---:|---:|---|
| zlib/silesia | Rust | 1,343.60 → 1,339.94 | -0.4% (-1.3% to +0.3%) | -0.6% | both signs |
| zlib/synthetic | Rust | 23.41 → 23.22 | -1.2% (-3.4% to +0.1%) | -0.2% | both signs |
| jq/access/name/1t | C++ | 33.73 → 33.42 | -0.6% (-3.3% to +2.4%) | +0.5% | both signs |
| jq/access/name/1t | Rust | 30.99 → 28.17 | -9.3% (-10.2% to -8.0%) | -11.2% | — |
| jq/access/name/1t | Zig Safe | 43.83 → 37.13 | -15.3% (-18.0% to -8.5%) | -0.2% | — |
| jq/canada/compact/1t | C++ | 8.73 → 9.11 | +4.5% (+2.4% to +4.9%) | +1.8% | — |
| jq/canada/compact/1t | Rust | 8.11 → 7.36 | -9.3% (-10.6% to -8.0%) | -10.9% | CPU gap |
| http/json/1w | Rust | 1,553,176 → 1,585,976 | +1.7% (+0.9% to +4.4%) | -10.9% | — |
| http/json/1w | Zig Safe | 1,339,960 → 1,364,512 | +4.0% (-0.7% to +5.7%) | -9.8% | both signs |
| btree/ycsb10m-u64 | Rust | 8,520.56 → 7,905.69 | -7.3% (-8.2% to -5.8%) | +2.6% | — |
| btree/ycsb10m-key16 | Rust | 11,840.74 → 9,022.85 | -23.8% (-27.8% to -22.7%) | -9.1% | — |
| bfs/rmat20-1t | C++ | 273.30 → 280.66 | +2.6% (+0.9% to +5.5%) | +0.1% | — |
| bfs/rmat20-4t | C++ | 213.22 → 209.02 | -3.7% (-5.8% to +9.6%) | -0.1% | both signs |
| raster2d/tiger | C++ | 26.30 → 20.06 | -23.7% (-26.8% to -22.8%) | -17.9% | — |
| raster2d/tiger | Rust | 30.19 → 22.81 | -24.5% (-25.8% to -24.3%) | -23.0% | — |
| raster2d/tiger | Blood | 26.30 → 26.57 | +1.0% (+0.7% to +1.5%) | -1.0% | — |
| raster2d/tiger | Zig Safe | 29.61 → 27.15 | -8.3% (-8.6% to -7.8%) | -9.0% | — |
| raster2d/tiger | Zig Fast | 19.69 → 20.74 | +5.5% (+5.0% to +8.0%) | -2.2% | — |
| cdcl-sat/3col120_5_2 | C++ | 212.10 → 214.83 | +1.1% (+0.1% to +4.2%) | -0.3% | — |
| cdcl-sat/3col60_5_9 | C++ | 3.21 → 3.19 | -1.3% (-3.4% to +2.9%) | +0.04% | both signs, short |
| mini-wasm/coremark | Blood | 64.36 → 65.34 | +1.5% (+0.7% to +4.1%) | -1.6% | — |
| mini-wasm/coremark | C++ | 51.36 → 51.79 | +1.9% (-2.1% to +8.2%) | -2.4% | both signs |
| mini-wasm/coremark | Rust | 50.75 → 53.46 | +4.4% (+3.7% to +6.1%) | -3.8% | — |
| mini-wasm/coremark | Zig Safe | 55.86 → 52.87 | -4.8% (-7.3% to -3.1%) | -2.6% | — |
| mini-wasm/coremark | Zig Fast | 56.59 → 54.39 | -4.0% (-17.4% to +2.7%) | -4.4% | both signs |
| mini-sql/tpch | C++ | 85.16 → 85.57 | -0.4% (-1.8% to +5.1%) | -8.0% | both signs |
| mini-sql/tpch | Rust | 96.03 → 95.31 | -1.1% (-1.6% to -0.1%) | -4.9% | — |
| mini-sql/tpch | Blood | 100.12 → 99.05 | -2.0% (-5.4% to +2.1%) | -7.0% | both signs |
| mini-uv/crates-10k | C++ | 61.93 → 64.47 | +3.3% (+0.8% to +9.2%) | 0.0% | — |
| mini-uv/crates-10k | Zig Fast | 62.17 → 60.32 | -3.3% (-6.2% to -2.6%) | -0.01% | — |

## What the counters show

![Change in retired user-mode instructions from A to B, for all 36 cases and five builds](instructions.png)

The [raw profiles](profiles.csv) cover a complete file invocation or one
HTTP server profile. In the table and chart we divide HTTP counters by
the requests handled during that profile, including the drain.
[Regenerate the figure](plot_instructions.py) with Python and matplotlib.

- **B+ tree.** Rust key16 went from 30.86M to 209.04M branch misses but
  from 42.15B to 31.37B cycles, and all four time pairs fell (−23.8%
  median). Rust u64 also fell in all four pairs (−7.3% median, −9.2%
  cycles). The [tree traces](traces/) check the same search results and
  structure.
- **BFS.** C++ 4t cycles fell from 889.0M to 597.1M (−32.8%) and median
  user CPU time fell from 160.41 to 136.74 ms after aligning `Batch` /
  `Worker` and replacing spinning semaphores with condition variables.
  Serial 1t instructions were unchanged (+0.1%) without raw pointer
  hoisting.
- **Raster.** C++ and Rust use packed RGBA arithmetic, retiring 17.9% and
  23.0% fewer instructions and cutting elapsed time by 23.7% and 24.5%
  with no probe warnings. Blood retired 1.0% fewer instructions with row
  slicing, while Zig Safe cut time by 8.3% (−9.0% instructions).
- **JSON and HTTP.** Rust retired 9–11% fewer instructions on the long jq
  cases after moving the document reservation off the common path. Rust
  JSON on one HTTP worker fell from 1,573 to 1,401 instructions per
  request; plaintext went from 1,395 to 1,399. C++ jq kept natural member
  cursors and standard `push`, leaving instructions near baseline (+0.5%
  on `access/name/1t`).
- **Wasm.** [CoreMark](traces/) executed the same 14,922,339 events. With
  the frame cached and memory opcodes in the jump table, Blood retired
  942.5M → 927.6M host instructions (−1.6%, vs +2.9% in the earlier
  `fetch_pc` attempt recorded in [codegen.md](codegen.md)); cycles were
  nearly flat (+0.3%) while branch misses rose 320.9K → 378.6K.
- **SQL and resolver.** Keeping standard `std::vector` and `std::string_view`
  in C++ reduced SQL instructions by 8.0% (batch reuse and bulk decode)
  and left mini-uv instructions unchanged (0.0%).

## Memory and initialization

Medians within each side. Minor faults do not imply disk reads. Zig Safe
can fill some unused capacity with 0xAA. After reducing the common output
hint for name and select, the drop in faults on name was much larger in
Safe than in Fast. Compact still reserves the full input length. The
counters alone cannot identify individual fill instructions.

| Case | Build | Minor faults | System ms | Peak MiB |
|---|---|---:|---:|---:|
| jq/access/name/1t | Zig Safe | 6,659.5 → 3,787.5 | 12.52 → 7.80 | 27.31 → 15.96 |
| jq/access/name/1t | Zig Fast | 3,619.0 → 3,618.0 | 8.19 → 6.25 | 15.29 → 15.24 |
| jq/access/select/1t | Zig Safe | 6,660.5 → 5,327.5 | 15.88 → 13.77 | 27.27 → 20.36 |
| jq/access/compact/1t | Zig Safe | 6,660.5 → 6,659.0 | 17.97 → 17.68 | 27.30 → 27.21 |
| raster2d/tiger | Rust | 2,085.5 → 1,158.5 | 3.80 → 5.68 | 5.97 → 6.34 |
| zlib/silesia | Rust | 47,827.5 → 47,826.0 | 99.87 → 96.04 | 69.23 → 69.18 |
| zlib/silesia | Blood | 35,123.5 → 35,126.5 | 97.93 → 86.19 | 90.04 → 90.18 |

Rust initializes the reserved raster frame explicitly (cutting minor
faults from 2,085.5 to 1,158.5) while retaining its idiomatic `vec![0; n]`
allocation for inflate. Allocator behavior still differs across ports,
including Blood on Silesia. See the separate
[C++ BFS allocation experiment](bfs/) for a localized example of recurrent
faults.

## Builds

B was built before A, one clean build and one driver edit per variant.
Both had CPUs 0–7. The C++ clean build changed from serial execution to
at most eight simultaneous compiles before linking. Cache and order
effects are possible. Do not interpret these as typical build times.

| Build | Clean s | Driver edit s | DWARF bytes | .text bytes |
|---|---:|---:|---:|---:|
| Blood | 2.972 → 3.377 | 2.772 → 2.923 | 3,308,608 → 0 | 577,952 → 579,040 |
| C++ | 9.565 → 2.369 | 1.232 → 1.231 | 0 → 0 | 162,749 → 163,405 |
| Rust | 6.730 → 7.080 | 4.677 → 4.828 | 0 → 0 | 458,207 → 463,487 |
| Zig Safe | 26.365 → 18.302 | 14.691 → 6.931 | 3,181,083 → 0 | 488,826 → 305,754 |
| Zig Fast | 24.057 → 16.642 | 11.784 → 5.274 | 2,040,436 → 0 | 341,627 → 185,945 |

The manifest retains the original allocation imports and reapplies the
v2 matcher to both sets of undefined symbols. A's C++ binary already
imported `_ZdlPvm@CXXABI_1.3.9`. Its first matcher missed this sized
delete; the import was not added by the source changes.

## Replay the observations

From the repository root with Python 3.11 or later:

```sh
python3 -B results/diagnostics/paired-v2/compare.py > changes.csv
```

[compare.py](compare.py) checks the file hashes, reconstructs HTTP wire
bytes, checks the execution order and probes, replays all 240 HTTP p99s
and server rates, then writes 180 rows. This reads the archive; it does
not run the workloads. In the CSV, times are seconds, RSS is KiB, p99 is
µs per batch and changes are fractions. Empty fields do not apply.

- [The manifest](collection.json) records revisions, tool and image locks,
  input and output digests, CPU and memory budgets, build measurements and
  ELF and .text fingerprints.
- [The 1,440 observations](samples.jsonl) include 2,640 per-CPU probes and
  3,932,160 latency batches. Rotate the sorted build list left by the
  zero-based case index. For case `i` and position `j`, warm up with
  `ABBA` and measure `ABBA BAAB` when `i + j` is even. Otherwise
  exchange A and B. Each side runs first in two of the four adjacent
  pairs. Do not remove observations or combine different builds.
- [The 360 profiles](profiles.csv) ran before timing. Use the unrotated
  sorted builds, alternating `AB` and `BA` by the same parity rule. For
  HTTP, `throughput` contains completed bursts, window ns and client CPU ns.
  Multiply the first field by the pipeline and add `drained_requests` to
  recover `profile_requests`. The timed rate excludes this drain.
