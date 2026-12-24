# What changed between the two releases

In one offline Linux x86-64-v3 guest we built both [A · e4a77db](https://github.com/Shomvel/lang-speed-bench/tree/e4a77dbfbab0a2c6fed03d8b00a4c2a6f1bd8525)
and [B · 2e12c63](https://github.com/Shomvel/lang-speed-bench/tree/2e12c630612647814259f7d31ea9758958f1dd55).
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

Of 180 blocks, **101** had changes in both directions, **31** had a
file median under 5 ms on at least one side and **7** had a CPU gap.
Labels can overlap. A CPU gap means that, on the same worker CPU in
one pair, the slower probe took at least 1.08 times the faster one.
This is a diagnostic for four pairs, distinct from the [25-round
rules](../../../SPEC/rules.md#paired-comparisons-paired-v2). Unmarked
cells can still be noisy. For example, the Rust Wasm changes span
more than 34 percentage points, all negative.

| Case | Build | A → B, ms or req/s | Paired change (min to max) | Instructions | Caution |
|---|---|---:|---:|---:|---|
| zlib/silesia | Rust | 1,287.44 → 1,317.47 | +2.3% (+1.9% to +2.9%) | -0.6% | — |
| zlib/synthetic | Rust | 23.18 → 23.89 | +2.8% (+1.4% to +3.5%) | -0.2% | — |
| jq/access/name/1t | C++ | 35.54 → 32.37 | -9.1% (-9.7% to -5.5%) | -14.0% | — |
| jq/access/name/1t | Rust | 31.37 → 28.08 | -10.2% (-11.6% to -10.1%) | -11.2% | — |
| jq/access/name/1t | Zig Safe | 45.39 → 38.18 | -15.9% (-16.3% to -15.2%) | -0.2% | — |
| jq/canada/compact/1t | C++ | 8.87 → 8.38 | -5.4% (-6.9% to -5.1%) | -13.3% | — |
| http/json/1w | Rust | 1,588,400 → 1,598,072 | +1.3% (-1.5% to +2.9%) | -10.9% | both signs |
| http/json/1w | Zig Safe | 1,505,920 → 1,456,760 | -0.6% (-7.1% to +0.2%) | -9.8% | both signs |
| btree/ycsb10m-u64 | Rust | 8,479.54 → 7,842.99 | -6.0% (-9.2% to +1.1%) | +2.6% | both signs |
| btree/ycsb10m-key16 | Rust | 11,302.71 → 8,624.84 | -22.8% (-24.2% to -18.4%) | -9.1% | — |
| bfs/rmat20-1t | C++ | 317.10 → 284.83 | -10.3% (-11.1% to -9.8%) | -9.2% | — |
| bfs/rmat20-4t | C++ | 269.03 → 237.44 | -10.2% (-12.6% to -0.03%) | -9.1% | — |
| raster2d/tiger | Rust | 35.45 → 26.56 | -24.9% (-25.6% to -23.6%) | -23.0% | — |
| raster2d/tiger | Zig Safe | 34.70 → 31.74 | -8.6% (-11.2% to -4.5%) | -9.0% | — |
| raster2d/tiger | Zig Fast | 23.46 → 24.69 | +5.6% (+5.2% to +5.9%) | -2.2% | — |
| cdcl-sat/3col120_5_2 | C++ | 241.67 → 242.89 | +0.5% (-0.6% to +1.1%) | +1.5% | both signs |
| cdcl-sat/3col60_5_9 | C++ | 3.71 → 3.56 | -3.3% (-5.2% to -0.7%) | +1.2% | short |
| mini-wasm/coremark | Blood | 73.97 → 75.98 | +3.0% (+0.1% to +4.4%) | +2.9% | — |
| mini-wasm/coremark | C++ | 59.11 → 61.17 | +3.0% (+1.8% to +8.0%) | -2.5% | — |
| mini-wasm/coremark | Rust | 59.29 → 55.03 | -7.7% (-38.3% to -3.5%) | -3.8% | — |
| mini-wasm/coremark | Zig Safe | 102.05 → 97.89 | -4.6% (-26.0% to -3.7%) | -2.6% | — |
| mini-wasm/coremark | Zig Fast | 63.01 → 63.07 | +0.2% (-3.7% to +9.5%) | -4.4% | both signs |
| mini-sql/tpch | C++ | 97.25 → 94.07 | -3.1% (-6.6% to +2.1%) | -30.6% | both signs |
| mini-sql/tpch | Rust | 115.16 → 113.18 | -1.5% (-21.0% to -0.3%) | -4.9% | — |
| mini-uv/crates-10k | C++ | 66.98 → 63.74 | -5.1% (-12.1% to -2.9%) | -11.3% | — |
| mini-uv/crates-10k | Zig Fast | 63.84 → 77.72 | +18.9% (-1.7% to +54.4%) | -0.01% | both signs |

## What the counters show

![Change in retired user-mode instructions from A to B, for all 36 cases and five builds](instructions.png)

The [raw profiles](profiles.csv) cover a complete file invocation or one
HTTP server profile. In the table and chart we divide HTTP counters by
the requests handled during that profile, including the drain.
[Regenerate the figure](plot_instructions.py) with Python and matplotlib.

- **B+ tree.** Rust key16 went from 30.69M to 209.75M branch misses but
  from 49.42B to 34.53B cycles. All four time pairs fell. The u64
  pairs disagreed. The [generated code](codegen.md) uses a branch for the
  key16 bound update and conditional moves remain in u64. The
  [tree traces](traces/) check the same search results and structure.
- **BFS.** Median C++ user CPU time went from 158.06 to 133.58 ms for
  1t and 270.23 to 162.95 ms for 4t. The alignment and blocking changes
  went in together with the cached CSR ranges. The comparison cannot
  assign a share of the difference to each one.
- **Raster.** C++ and Rust now use packed RGBA arithmetic. The profiles
  retired 17.9% and 23.0% fewer instructions. One C++ probe pair differed
  by 29.5%, so we do not use its elapsed change as evidence. Zig Fast's
  time increased in all four pairs despite fewer instructions.
- **JSON and HTTP.** C++ and Rust retired fewer instructions on all 17 jq
  cases. Rust JSON on one HTTP worker fell from 1,573 to 1,401 instructions
  per request; plaintext went from 1,395 to 1,399. Changes in JSON throughput
  went both ways for Rust and Zig Safe.
- **Wasm.** [CoreMark](traces/) executed the same 14,922,339 events. Blood
  retired 942.5M → 970.2M host instructions and recorded 293,780 → 367,884
  branch misses. The [new dispatch](codegen.md#blood-dispatch) reaches the
  memory case directly but the local handlers do more work. C++ elapsed
  time also rose despite fewer instructions.
- **SQL and resolver.** C++ SQL retired 30.6% fewer instructions, but
  individual elapsed changes ranged from −6.6% to +2.1%. C++ mini-uv
  reduced instructions by 11.3%. Zig Fast's resolver pairs range from
  −1.7% to +54.4%; its instructions changed by less than 0.1%.

## Memory and initialization

Medians within each side. Minor faults do not imply disk reads. Zig Safe
can fill some unused capacity with 0xAA. After reducing the common output
hint for name and select, the drop in faults on name was much larger in
Safe than in Fast. Compact still reserves the full input length. The
counters alone cannot identify individual fill instructions.

| Case | Build | Minor faults | System ms | Peak MiB |
|---|---|---:|---:|---:|
| jq/access/name/1t | Zig Safe | 6,660.0 → 3,786.0 | 17.60 → 8.02 | 27.29 → 15.89 |
| jq/access/name/1t | Zig Fast | 3,619.0 → 3,617.0 | 8.33 → 9.51 | 15.24 → 15.20 |
| jq/access/select/1t | Zig Safe | 6,661.0 → 5,327.0 | 15.97 → 11.87 | 27.32 → 20.26 |
| jq/access/compact/1t | Zig Safe | 6,662.0 → 6,658.0 | 12.50 → 13.74 | 27.28 → 27.12 |
| raster2d/tiger | Rust | 2,087.0 → 1,158.5 | 1.97 → 1.88 | 5.98 → 6.31 |
| zlib/silesia | Rust | 47,828.5 → 47,827.0 | 99.88 → 117.89 | 69.14 → 69.25 |
| zlib/silesia | Blood | 35,123.5 → 35,125.5 | 85.68 → 88.18 | 90.16 → 90.05 |

Rust now explicitly initializes the reserved frame and inflate output.
Raster had fewer faults. Both inflate cases took longer in all four
pairs. Allocator behavior still differs across ports, including Blood on
Silesia. See the separate [C++ BFS allocation experiment](bfs/) for a
localized example of recurrent faults.

## Builds

B was built before A, one clean build and one driver edit per variant.
Both had CPUs 0–7. The C++ clean build changed from serial execution to
at most eight simultaneous compiles before linking. Cache and order
effects are possible. Do not interpret these as typical build times.

| Build | Clean s | Driver edit s | DWARF bytes | .text bytes |
|---|---:|---:|---:|---:|
| Blood | 2.873 → 3.072 | 2.719 → 2.725 | 3,308,608 → 0 | 577,952 → 579,040 |
| C++ | 9.417 → 2.409 | 1.232 → 1.182 | 0 → 0 | 162,749 → 163,514 |
| Rust | 6.678 → 7.032 | 4.574 → 4.725 | 0 → 0 | 458,207 → 463,519 |
| Zig Safe | 26.063 → 18.499 | 14.288 → 6.976 | 3,181,083 → 0 | 488,826 → 305,754 |
| Zig Fast | 23.457 → 16.595 | 11.785 → 5.223 | 2,040,436 → 0 | 341,627 → 185,945 |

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
