# Reading a run

Each directory contains a **separate guest**. Keep both the absolute numbers
and the comparisons within that directory. See [measurement rules](../SPEC/rules.md)
and the [host requirements](../env/README.md).

| Run | Measured workloads | Rounds | Cases | Builds | Samples | Checks/build |
|---|---|---:|---:|---:|---:|---:|
| [M1 pilot](20261224-linux-x86_64-v3-m1/report.md) | Inflate | 15 | 2 | 5 | 150 | 26 |
| [M2 pilot](20261224-linux-x86_64-v3-m2/report.md) | Inflate, JSON and HTTP | 15 | 25 | 5 | 1,875 | 56 |
| [M3 · v0.9 baseline](20261224-linux-x86_64-v3-m3/report.md) | All seven atomic workloads | 15 | 33 | 5 | 2,475 | 69 |
| [M4 pilot](20261224-linux-x86_64-v3-m4/report.md) | Three subsystems | 15 | 3 | 5 | 225 | 7 |

From a full Git clone, run this from the repository root. No Linux guest,
compiler, network or additional Python package is needed to replay receipts.

```sh
python3 -B harness/verify_results.py --git results/20261224-linux-x86_64-v3-m2
```

The verifier reads four files covered by `SHA256SUMS`:

- `env.json`: source revision, image recipe, resource checks, tools, inputs,
  build plans and hashes, agreement with the independent oracles, emitted
  symbols and separate hardware counter runs.
- `samples.jsonl`: one sample per measured invocation, in execution order.
  HTTP records include the wrk transcript and the second client's latency
  histogram. They cover different measurements.
- `summary.json`: median, median absolute deviation, inclusive-quartile
  IQR, min and max. Each speed ratio compares medians with the same case's
  C++ median. The ratio is inverted for elapsed time.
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

### Static disassembly supplements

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

All 20 pilot builds matched byte-for-byte. Only Rust's executable totals
and global top-twelve symbols changed. All 243 selected workload entries
matched with no ambiguous names.

| Pilot | Rust rows before | Rust rows by address | Omitted ranges | Checked workload entries, all builds |
|---|---:|---:|---:|---:|
| [M1](20261224-linux-x86_64-v3-m1/disassembly.json) | 58,215 | 69,618 | 98 | 14 |
| [M2](20261224-linux-x86_64-v3-m2/disassembly.json) | 62,274 | 73,794 | 101 | 49 |
| [M3](20261224-linux-x86_64-v3-m3/disassembly.json) | 71,205 | 83,367 | 116 | 131 |
| [M4](20261224-linux-x86_64-v3-m4/disassembly.json) | 75,837 | 87,939 | 115 | 49 |

## Rerun the experiment

On the native Linux host described in the [environment guide](../env/README.md),
choose one of the published directories and a new output path. For example:

```sh
python3 -B harness/reproduce.py results/20261224-linux-x86_64-v3-m4 ./out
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
run=results/20261224-linux-x86_64-v3-m4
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
  Every build runs in each position once per cycle. Each ratio compares
  the two medians **in that cycle**. Use this to see when a small difference
  reverses direction over time. The cycles are descriptive, not independent
  guest replications or confidence intervals. The main table uses all rounds.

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
