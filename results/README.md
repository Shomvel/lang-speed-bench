# Reading a run

Each dated directory contains a run from **one separate guest**. Keep the
comparisons within that directory. The [measurement rules](../SPEC/rules.md)
describe the current method. See also the [host requirements](../env/README.md).

| Run | Measured workloads | Rounds | Cases | Builds | Samples | Checks/build |
|---|---|---:|---:|---:|---:|---:|
| [Paired v2](20261224-linux-x86_64-v3-paired-v2/report.md) | All ten workloads | 25 | 36 | 5 | 4,500 | 98 |
| [Paired v1](20261224-linux-x86_64-v3-paired-v1/report.md) | All ten workloads | 25 | 36 | 5 | 4,500 | 98 |
| [Original full run](20261224-linux-x86_64-v3/report.md) | All ten workloads | 25 | 36 | 5 | 4,500 | 76 |
| [M1 pilot](20261224-linux-x86_64-v3-m1/report.md) | Inflate | 15 | 2 | 5 | 150 | 26 |
| [M2 pilot](20261224-linux-x86_64-v3-m2/report.md) | Inflate, JSON and HTTP | 15 | 25 | 5 | 1,875 | 56 |
| [M3 · v0.9 baseline](20261224-linux-x86_64-v3-m3/report.md) | All seven atomic workloads | 15 | 33 | 5 | 2,475 | 69 |
| [M4 pilot](20261224-linux-x86_64-v3-m4/report.md) | Three subsystems | 15 | 3 | 5 | 225 | 7 |

From a full Git clone, run this from the repository root. No Linux guest,
compiler, network or additional Python package is needed to replay receipts.

```sh
python3 -B harness/verify_results.py --git results/20261224-linux-x86_64-v3-paired-v2
```

The verifier reads four files covered by `SHA256SUMS`:

- `env.json`: source revision, image recipe, resource checks, tools, inputs,
  build plans and hashes, agreement with the independent oracles, emitted
  symbols and separate hardware counter runs. Paired v1 includes 125
  unscored BFS measurements, v2 includes 375 after warmups.
- `samples.jsonl`: one sample per measured invocation, in execution order.
  HTTP records cover two distinct measurements: throughput and a fresh
  run for batch latency. Paired v1 and v2 check every response with a native
  client. Earlier runs used wrk for throughput and a different load.
- `summary.json`: median, median absolute deviation, inclusive-quartile
  IQR, min and max. The comparison method is described below.
- `report.md`: presentation of the same medians, MADs, speed ratios, and
  a single build and rebuild per executable.

For M2 onward `collection.json` records the launcher's transfer and teardown
checks. Its receipt digest covers the exact `SHA256SUMS` file. The tree ID
is stable across Git versions; the compressed transport archive hash records
the particular upload. With `--git`, check the tree, source manifest, tool
lock and input digests against the recorded commit. This requires the
original commits in the clone; omit the flag for offline statistics replay
from a standalone directory. These checks establish consistency, not
independent attestation of a host.

## Reading paired v2

The [rules](../SPEC/rules.md#paired-comparisons-paired-v2) specify how
same-round ratios, build budgets and stability checks work. To explain a
flag, run [stability.py](diagnostics/stability.py) with a paired directory
as its only argument. It verifies the run before writing CSV:

- Each comparison includes the two individual probe series and a pooled
  series **per worker CPU**. `width` is P80/P20 − 1. The other two checks
  use `center_gap` and `relative_iqr`. All are fractions.
- `p99_us` rows test HTTP batch latency. `wall_s` rows test the 5 ms startup
  limit on the two file medians. The `observed_flag` column applies the v2
  criteria to the individual series. `published_flags` always gives all
  reasons from the original comparison, including those unrelated to probes.
- On v1, missing probes have no rows. See [what v1 missed](../SPEC/fairness.md#what-paired-v1-missed).
  On v2, the script checks that the combined `probe`, `tail` and `startup`
  decisions agree with the published ones for every comparison.

### What was withheld (paired v2)

Of 144 comparisons against C++ in [paired v2](20261224-linux-x86_64-v3-paired-v2/),
we report **75** speed ratios and withhold **69**. There were 27 `startup`,
25 `split`, 24 `tail`, 8 `probe`, 3 `spread` and 1 `drift` flags; a
comparison can have several. No comparison triggered `client` or `load`.
Sixteen C++ reference cells also show flags; they are excluded from the
144 comparisons. All five clean executables match the candidate executables
in the [36-case same-guest A/B comparison](diagnostics/paired-v2/)
byte-for-byte.

- **HTTP (24 withheld, 16 by `tail` alone):** all 250 four-worker plaintext
  and JSON windows met the CPU criteria (median client use 2.80–2.99 cores,
  server 3.95–3.96) and throughput central gaps were 0.6–2.6%. Batch
  `p99_us` crossed the `tail` limit (P80/P20 − 1 ≥ 20% or IQR/median ≥ 10%)
  on all six routes, including C++ (relative IQR 11.0–31.0%). Both `health`
  routes also triggered `split`, plus `drift` for Blood 1w and `spread` for
  Zig Safe 4w.
- **Short commands (27 withheld, 23 by `startup` alone):** seven cases had
  a file median under 5 ms: `jq/mixed/name/1t` (all except Zig Safe at
  5.98 ms), `jq/mixed/name/4t`, `jq/mixed/select/4t`, `jq/mixed/compact/4t`
  (also `split`), `jq/twitter/compact/1t`, `jq/citm_catalog/compact/1t` and
  `cdcl-sat/3col60_5_9`.
- **Core-speed probes and slow B+ tree rounds (8 withheld):** both B+ tree
  cases crossed the v2 `probe` span and IQR thresholds despite small
  adjacent probe steps (central gaps 2.4–5.3%, below the v1 8% step limit).
  On `btree/ycsb10m-key16`, rounds 1–5 also ran in 18.19–37.56 s versus
  7.57–15.79 s in rounds 6–25, triggering `split` on all five builds (plus
  `spread` on Zig Fast). All 23 serial observations in the run at or above
  2× their case/build median occurred in rounds 1–5 of `btree/ycsb10m-key16`.
  By contrast, `zlib/silesia` had probe P80/P20 spans of 3.1–5.2% and all
  four comparisons are reportable.
- **Other serial splits and spread (10 withheld):** `mini-wasm/coremark`
  (C++ central gap 14.6%, Blood 12.5%, Zig Safe 37.3%), `mini-sql/tpch`
  (central gaps 10.3–26.6% across all five builds), `jq/access/name/4t`
  (Rust 9.0%) and `bfs/rmat20-4t` (Zig Safe `spread`).

Slowest single round per build on the two probe-flagged B+ tree cases and
`zlib/silesia` (times in s, probes in ms; leave-one-out relative change on
paired ratios was −0.39% to +0.19% on `u64`, −1.15% to +0.32% on `key16`
and −0.13% to +0.05% on `silesia`):

| Case | Build | Median wall s | Slowest round | Wall s | CPU s | Probe / median ms | Involuntary switches / median | Probe P80/P20 − 1 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| btree/ycsb10m-u64 | Blood | 9.095 | 10 | 11.696 | 11.685 | 1.607 / 1.386 | 31 / 27 | 12.7% |
| btree/ycsb10m-u64 | C++ | 6.666 | 4 | 8.738 | 8.732 | 1.516 / 1.430 | 26 / 21 | 12.6% |
| btree/ycsb10m-u64 | Rust | 8.685 | 10 | 10.782 | 10.772 | 1.518 / 1.411 | 47 / 26 | 10.8% |
| btree/ycsb10m-u64 | Zig Safe | 7.620 | 5 | 9.850 | 9.844 | 1.548 / 1.398 | 32 / 21 | 10.9% |
| btree/ycsb10m-u64 | Zig Fast | 7.070 | 10 | 11.149 | 11.139 | 1.564 / 1.395 | 36 / 22 | 11.2% |
| btree/ycsb10m-key16 | Blood | 11.770 | 1 | 37.558 | 31.376 | 1.587 / 1.460 | 107 / 28 | 14.9% |
| btree/ycsb10m-key16 | C++ | 9.722 | 3 | 29.031 | 28.399 | 1.630 / 1.481 | 76 / 26 | 15.4% |
| btree/ycsb10m-key16 | Rust | 10.743 | 2 | 31.607 | 30.673 | 1.653 / 1.478 | 74 / 33 | 14.4% |
| btree/ycsb10m-key16 | Zig Safe | 10.310 | 1 | 30.427 | 27.384 | 1.641 / 1.432 | 71 / 26 | 15.6% |
| btree/ycsb10m-key16 | Zig Fast | 9.684 | 1 | 29.176 | 28.205 | 1.783 / 1.485 | 55 / 26 | 15.7% |
| zlib/silesia | Blood | 1.336 | 10 | 1.399 | 1.399 | 1.521 / 1.420 | 3 / 12 | 3.1% |
| zlib/silesia | C++ | 1.316 | 11 | 1.376 | 1.375 | 1.463 / 1.407 | 4 / 20 | 3.4% |
| zlib/silesia | Rust | 1.364 | 12 | 1.424 | 1.420 | 1.474 / 1.413 | 16 / 16 | 4.7% |
| zlib/silesia | Zig Safe | 1.378 | 16 | 1.443 | 1.442 | 1.441 / 1.432 | 4 / 18 | 5.2% |
| zlib/silesia | Zig Fast | 1.323 | 10 | 1.394 | 1.391 | 1.499 / 1.419 | 22 / 19 | 3.5% |

In the slow `btree/ycsb10m-key16` rounds, wall time, process CPU time,
core-speed probes and involuntary context switches all rose together; the
records retain every observation and withhold the ratios under the preset
`split` and `probe` rules without asserting a host cause.

### BFS measurement blocks (paired v2)

The warmed 15-round diagnostic block (375 invocations, 825 CPU probes) ran
next to the scored BFS block. Unlike v1, every decode-only median stayed
well below the scored 1t median, but all 15 diagnostic estimates triggered
a preset flag (11 `spread`, 5 `drift`; Zig Fast 1t triggered both) and are
replaced by flags in [report.md](20261224-linux-x86_64-v3-paired-v2/report.md).
The raw medians in ms from
[env.json](20261224-linux-x86_64-v3-paired-v2/env.json) and
[summary.json](20261224-linux-x86_64-v3-paired-v2/summary.json) are:

| Build | Diagnostic decode | Diagnostic 1t | Scored 1t | Diagnostic 4t | Scored 4t |
|---|---:|---:|---:|---:|---:|
| Blood | 170.74 | 264.11 | 292.08 | 237.28 | 247.89 |
| C++ | 170.48 | 261.00 | 291.42 | 235.81 | 244.01 |
| Rust | 171.45 | 274.21 | 305.82 | 243.40 | 252.00 |
| Zig Safe | 186.20 | 309.46 | 346.89 | 273.37 | 292.77 |
| Zig Fast | 169.80 | 278.29 | 313.64 | 234.92 | 249.93 |

Diagnostic 1t ran 9.6–11.3% faster than scored 1t, crossing the 8% `drift`
limit on all five builds. Decode and 4t extra-pass series crossed the
`spread` limits (IQR/median ≥ 10% or P80/P20 − 1 ≥ 20%).

### Sensitivity to round order (paired v2)

```sh
python3 -B results/diagnostics/sensitivity.py results/20261224-linux-x86_64-v3-paired-v2
```

| Comparison group | Count | Balanced flip | Blocks straddle | Omissions straddle | Omission shift ≥5% |
|---|---:|---:|---:|---:|---:|
| Reportable | 75 | 0 | 6 | 1 | 0 |
| Withheld | 69 | 1 | 9 | 1 | 0 |

Zero reportable comparisons flipped sides on the first 20 balanced rounds
or shifted by 5% across five-round omissions. Six reportable comparisons
straddled 1 across five-round blocks (`zlib/silesia` Zig Fast,
`bfs/rmat20-1t` Blood, `bfs/rmat20-4t` Blood/Rust/Zig Fast and
`mini-uv/crates-10k` Zig Fast); only `bfs/rmat20-4t` Blood (0.99×)
straddled 1 across block omissions. Treat these as near ties.

## Reading paired v1

Pair each observation with C++ in the same case and round. Take the
median of those ratios: C++ / variant for elapsed time, variant / C++
for throughput. A printed ratio above one favors the variant. A comparison
can be sensitive to variation even when neither individual MAD looks large.
The [predeclared checks](../SPEC/rules.md#paired-comparisons-paired-v1)
withhold the ratio if either side has separated times or probes, if the
paired ratios vary too much or disagree with the ratio of medians, or if
pipelined HTTP shows high client or low server CPU use. All observations
remain available. Flags describe sensitivity, not a cause or a statistical
significance level.

HTTP plaintext and JSON use 64 connections, with 32 requests per burst
for throughput and 16 per batch for latency. Health uses a single connection
and a single request per batch at both worker counts. Throughput excludes
the final burst drained per connection. The median p99 is over the **25
batch p99s**, not the pooled requests. See the [client calibration](diagnostics/http/)
and the [same-guest implementation comparison](diagnostics/implementation/).
The [thread CPU diagnostic](diagnostics/http/#can-one-client-thread-still-be-saturated)
also samples each native client worker. A separate [BFS thread trace](diagnostics/bfs/)
checks worker reuse across levels, roots and repeated traversals. These
experiments have their own builds and schedules. They contribute no
observations to a scored run.

### What was withheld

Of 144 comparisons against C++, we report **117** speed ratios and
withhold **27**. There were 20 `split`, 14 `spread` and 3 `drift` flags;
a comparison can have several. No pair triggered `probe`, `client` or
`load`. Three reference cells also show flags. They are excluded from
the 144 comparisons. The four affected serial primary distributions were
Blood, Rust and Zig Safe on Silesia and Rust on the 16-byte tree.
The 2,875 serial probes showed no split by the preset rule.

### Four-worker HTTP

All 250 plaintext and JSON windows had client use below 3.6 cores and
server use of at least 3.8 cores. Despite that headroom, timings shifted
across rounds. For each build divide the median requests/s over rounds
1–5 by that build's median over rounds 6–25. The table gives the range
across the five builds. The last column is the largest central gap in
the 25 sorted C++ rates, as defined by the [split rule](../SPEC/rules.md#paired-comparisons-paired-v1).

| Route | First five / last twenty | C++ gap |
|---|---:|---:|
| Plaintext | 129.6–133.8% | 9.30% |
| JSON | 65.6–74.0% | 20.01% |
| Health | 76.4–89.7% | 11.71% |

A split in C++ alone is enough to withhold every ratio in that row.
All five builds shifted in the same direction within a route. The
records do not isolate the cause. Health uses one connection and is
exempt from both CPU thresholds. These time blocks describe the
observations; neither was used to select rounds.

### BFS measurement blocks

The five diagnostic rounds include the same one- and four-lane commands
as the later 25 scored rounds, in addition to read/decode and eight-pass
runs. These are **medians in ms** for the same input and executables. In
[env.json](20261224-linux-x86_64-v3-paired-v1/env.json), group
`bfs_diagnostics` by variant and take the median of `wall_s` for each
mode. The scored columns come from [the main table](20261224-linux-x86_64-v3-paired-v1/report.md).

| Build | Diagnostic decode | Diagnostic 1t | Scored 1t | Diagnostic 4t | Scored 4t |
|---|---:|---:|---:|---:|---:|
| Blood | 337.76 | 424.02 | 246.09 | 341.78 | 212.86 |
| C++ | 273.53 | 476.99 | 271.37 | 424.04 | 239.31 |
| Rust | 303.73 | 450.88 | 256.06 | 375.57 | 220.50 |
| Zig Safe | 266.39 | 481.55 | 293.00 | 400.13 | 254.90 |
| Zig Fast | 272.77 | 435.63 | 259.13 | 353.00 | 210.99 |

For four builds even the earlier decode-only median exceeded the later
full 1t time. Read/decode alone is substantial, but the data do not
support attributing a percentage of a scored run to it. The estimates
for an additional pass use only the paired runs **within** the
[diagnostic block](../SPEC/05-bfs.md#separate-diagnostics).

### Sensitivity to round order

Run the [order diagnostic](diagnostics/sensitivity.py) on a verified set
of paired-v1 samples. It prints the names of reportable comparisons that
meet at least one condition, then counts each condition separately for
reportable and withheld comparisons. These are descriptive checks; they
do not replace scores or change which results are shown.

```sh
python3 -B results/diagnostics/sensitivity.py results/20261224-linux-x86_64-v3-paired-v1
```

- `balanced_flip`: the paired median changes sides of 1 when keeping
  only complete forward/reverse cycles (the first 20 of 25 rounds).
  These balance ordered neighbors within rows as well as positions.
- `blocks_straddle`: the five separate five-round medians include values
  on both sides of 1.
- `omissions_straddle`: the five estimates that each omit a different
  five-round block include values on both sides of 1.
- `omission_shift_5pct`: at least one of those estimates differs by 5%
  or more from the full paired median, relative to that median.

In the [25-round run](20261224-linux-x86_64-v3-paired-v1/) the results were:

| Comparison group | Count | Balanced flip | Blocks straddle | Omissions straddle | Omission shift ≥5% |
|---|---:|---:|---:|---:|---:|
| Reportable | 117 | 3 | 8 | 3 | 0 |
| Withheld | 27 | 2 | 10 | 3 | 0 |

The same three reportable comparisons changed sides after removing
the last block and straddled 1 across omissions: Zig Safe on
`jq/access/compact/4t`, Zig Fast on `btree/ycsb10m-key16` and Rust on
`mini-wasm/coremark`. All three round to 1.00×. Interpret them as near
ties. The reduced samples overlap heavily; these diagnostics are not
statistical significance tests.

## Variation in the original full run

The following analysis describes [the original 76-check run](20261224-linux-x86_64-v3/).
It and the four pilots used the ratio of medians and did not withhold ratios.

Across the 180 primary distributions, the median ratio of MAD to median
was 1.15%. These 27 cells exceeded 5%. The cutoff is descriptive: no
observation or case was removed. To inspect the exact values, divide
`mad` by `median` in the [cases export](#export-for-analysis).

| Case | Builds with MAD above 5% of median |
|---|---|
| zlib/silesia | Rust, Zig Fast |
| jq/access/name/1t | All five |
| jq/access/select/1t | Blood, Rust, Zig Fast |
| jq/mixed/select/1t | Zig Safe |
| jq/twitter/compact/1t | Blood, C++, Rust, Zig Safe |
| jq/citm_catalog/compact/1t | C++, Rust, Zig Fast, Zig Safe |
| http/json/1w | All five |
| http/health/1w | Rust, Zig Fast, Zig Safe |

The largest relative MAD was 20.60% for Blood on `jq/access/select/1t`.
In 31 of the 144 non-reference comparisons the five complete cycles included
both a speed ratio below 1 and a ratio above 1: 18 for HTTP, 11 for JSON
queries and two for Inflate. For instance, four-worker plaintext had a narrow
spread of full-run throughput medians, but no build consistently led C++ or
trailed it in every cycle. Use the unrounded `rotations` CSV to see this.
Neither metric estimates a confidence interval.

The 750 HTTP samples contain 12,288,000 measured latency batches covering
135,168,000 responses. These counts exclude the separate wrk throughput runs.
The [raw file](20261224-linux-x86_64-v3/samples.jsonl) retains every histogram.

## Static disassembly supplements

This correction applies only to the five historical runs. The current
inspector distinguishes ranges with identical names during collection.

The first inspector keyed code blocks by demangled symbol name. If
two ranges had the same label, it kept only the last. This can affect
whole-executable counts and the list of largest functions. It does not
affect execution, timing, dynamic counters, ELF sizes or output checks.

Where present, `disassembly.json` supplies a separate recount. The original
four files and `SHA256SUMS` remain byte-for-byte intact. A clean offline
rebuild used the recorded commit, tools, application paths and plan.
Only identical executable SHA-256s qualify. Two views from the locked GNU
objdump (`-dw` and `-dC --no-show-raw-insn`) were joined by instruction
address, with a width and overlap check. Each collision records all
occurrences as [section, first address, exclusive end, instruction count].
The correction adds back every occurrence except the last, then checks
the resulting total against the sum across sections. `selected` prefixes
each range with its name, including the original workload filters and
the top twelve symbols for each executable.

The supplement's `receipt_sha256` binds it to the exact **env.json** file,
not to the collection record. The verifier checks this identity, both
binary digests, the omitted ranges, totals and reported changes to symbol
selection. It does not need to download or execute any binary. The CSV
export uses the recounted selections and reports their addresses.

All five full-run builds and all 20 pilot builds matched byte-for-byte.
Only Rust's executable totals and global top-twelve symbols changed.
All 423 selected workload entries (180 full, 243 pilot) matched with
no ambiguous names.

| Run | Rust rows before | Rust rows by address | Omitted ranges | Checked workload entries, all builds |
|---|---:|---:|---:|---:|
| [Full](20261224-linux-x86_64-v3/disassembly.json) | 90,483 | 103,231 | 130 | 180 |
| [M1](20261224-linux-x86_64-v3-m1/disassembly.json) | 58,215 | 69,618 | 98 | 14 |
| [M2](20261224-linux-x86_64-v3-m2/disassembly.json) | 62,274 | 73,794 | 101 | 49 |
| [M3](20261224-linux-x86_64-v3-m3/disassembly.json) | 71,205 | 83,367 | 116 | 131 |
| [M4](20261224-linux-x86_64-v3-m4/disassembly.json) | 75,837 | 87,939 | 115 | 49 |

## Rerun the experiment

On the native Linux host described in the [environment guide](../env/README.md),
choose one of the published directories and a new output path. For example:

```sh
python3 -B harness/reproduce.py results/20261224-linux-x86_64-v3-paired-v2 ./out
```

This executes code from the recorded Git revision. It checks the baseline
first, builds its image from Git, runs it offline, and compares the new
receipt against the original inputs, tools, build variants, schedule and
expected output digests. Times, binary digests, process IDs and connection
placement can vary. Use `LANGBENCH_IMAGE` to supply a matching image or
`LANGBENCH_ADAPTER` to select a different isolated backend. The adapter
must honor the revision argument even if HEAD has moved.

The lower-level launcher accepts a commit in `LANGBENCH_REVISION` (default
HEAD). It snapshots that commit's verifier before dispatch. M1 predates
the separate verifier; the launcher uses its starting checkout's committed
verifier in that case. Reproduction needs the recorded commits, so keep
the source history when integrating the stack.

## Export for analysis

Use one directory at a time. The exporter checks the original receipts
before printing anything to stdout; diagnostic messages go to stderr.

```sh
run=results/20261224-linux-x86_64-v3-paired-v2
python3 -B harness/export.py --git "$run" > cases.csv
python3 -B harness/export.py --table builds "$run" > builds.csv
python3 -B harness/export.py --table symbols "$run" > symbols.csv
python3 -B harness/export.py --table rotations "$run" > rotations.csv
```

- `cases`: one row per case and build. The primary distribution is in seconds
  (`wall_s`) or requests/second (`rps`). A ratio over one favors that build
  over C++. HTTP p99 is in microseconds per batch, with the request count
  alongside. Resource columns are medians. The peak memory column sums
  worker peaks **within** each measurement before taking the median.
- In paired v1 and v2, read `speedup_vs_cpp` for reportable comparisons. It is
  **blank** when `flags` lists one or more reasons. The diagnostic
  `paired_median` and `ratio_of_medians` remain available to explain
  disagreements. `probe_ns` measures time for a fixed amount of work on
  the worker CPUs (median across cores for parallel cases in v2), not clock
  frequency. HTTP includes both burst sizes, `client_cores` and `server_cores`.
- `profile_*` columns come from a separate invocation. For HTTP, divide by
  that row's `profile_requests` for per-request counters. For other workloads
  each count covers the entire command, including all shards. Blank cells
  mean unavailable or inapplicable, never zero.
- `builds`: one row per executable, including clean build, rebuild, size,
  binary digest and observed allocator imports.
- `symbols`: disassembly counts for up to eight matching emitted symbols per
  workload and build. The compiler can inline code or move it out of line.
  Do not use this table to estimate execution frequency.
- `rotations`: one row per case, build and complete cycle. In a five-build
  run, rounds 1–5 form the first cycle, rounds 6–10 the second, and so on.
  Every build runs in each position once per cycle. Paired v1 computes
  same-round ratios within that cycle and carries over the full-run flags
  and suppression. Older runs compare the two medians within the cycle.
  Use this to see when a small difference reverses direction over time.
  The cycles are descriptive, not independent guest replications or
  confidence intervals. The main table uses all rounds.

## Pilot limitations

Earlier pilots use the original polling sampler. Do not use them to compare
memory with later runs. The newer format identifies its process accounting
in `env.json`. Only a profile with its own `profile_loads` entry can be
normalized by HTTP requests.

During M2 the checkout's launcher changed length while Bash was waiting for
the adapter. The guest and transfer both finished successfully, but Bash
then failed before local verification. The five files were replayed from a
fresh archive of the measured revision (`d068713`), and again with the fixed
launcher while changing the checkout. Neither replay retimed any sample.
The launcher now snapshots the verifier before dispatch and finishes inside
the already parsed shell function.
