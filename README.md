# lang-speed-bench

**Aligned Native** compares four implementations across ten workloads on
Linux x86-64-v3. C++ is the 1.00× reference. Rust and Blood each have one
release configuration; Zig runs the same source with safety checks on and
off. These results are specific to the programs, inputs, compiler versions
and CPU below.

[Run and raw data](results/20261224-linux-x86_64-v3/) ·
[Reproduce](#reproduce) · [Rules](SPEC/rules.md) ·
[Alignment and limitations](SPEC/alignment.md) · [Earlier runs](results/README.md)

## Results

A single offline guest built and checked all five applications at
[9392ed5](https://github.com/Shomvel/lang-speed-bench/tree/9392ed57c2b3a84aa598d6645c5c85a3c6866cea).
Each passed 76 checks before timing. The harness discarded two warmups
per build and case, then rotated each build through each position five
times. **36 cases × 5 builds × 25 rounds = 4,500 retained samples**.

Read each cell as **median ± median absolute deviation (speed vs C++)**.
For elapsed time, speed is C++ time divided by candidate time. For HTTP
it is candidate requests per second divided by C++ requests per second.
Higher ratios are better. Differences smaller than the run-to-run variation
are weak evidence. Seventeen rows are JSON cases, so a simple win count
would overweight one workload.

HTTP p99 is the median of 25 independently measured batch percentiles.
Each sample uses 16,384 closed-loop batches with response validation.
A batch contains **16 requests** for plaintext and JSON, and **one** for
health. [Why not wrk latency?](SPEC/03-http.md#latency)

### What stood out in this run

- C++ had the shortest median time for both B+ tree traces: 6.33 s
  for 64-bit keys and 7.50 s for 16-byte keys. Median peak memory with the
  wider keys ranged from 560 to 592 MiB across builds.
- Zig Fast completed the Tiger raster in 21.31 ms (1.78× C++), and
  Blood in 26.43 ms (1.43×). Rust resolved the package snapshot in
  56.97 ms (1.30×) with a 24.8 MiB median peak versus 39.8 MiB for C++.
- Four-worker plaintext throughput clustered at 3.98–4.02 million
  requests/s. All four comparisons with C++ changed direction across
  the five cycles. The four-thread BFS gains were 1.01–1.16× relative
  to each build's own serial run.

The [variation notes](results/README.md#variation-in-the-full-run) flag
the cases with the most variation and explain the complete-cycle check.

### Charts

![Speed relative to C++ across 36 cases and five builds](charts/speed.svg)

All bars start at zero and share one scale. The vertical line marks C++
(1×). Longer bars mean higher speed. An asterisk marks ratios
that crossed 1× between cycles. A dot marks relative MAD above 5%.
Both use unrounded values. The table below includes the absolute medians.

<details>
<summary>Peak memory, build times and executable sizes</summary>

![Median peak memory in MiB, scaled within each case](charts/memory.svg)

![Clean build, one-file rebuild, stripped size and code size](charts/builds.svg)

</details>

Regenerate the charts with [Python 3.11+](harness/charts.py) from a full
clone. The script verifies the run before drawing. Append `--check` to
compare the SVGs without writing files.

```sh
python3 -B harness/charts.py --git results/20261224-linux-x86_64-v3 charts
```

### Measurements

| Case | Unit | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---|---:|---:|---:|---:|---:|
| zlib/silesia | ms | 1526.86 ± 19.52 (0.98×) | 1498.50 ± 29.11 (1.00×) | 1597.56 ± 100.80 (0.94×) | 1684.69 ± 24.93 (0.89×) | 1732.11 ± 159.00 (0.87×) |
| zlib/synthetic | ms | 34.01 ± 0.25 (1.02×) | 34.56 ± 0.40 (1.00×) | 36.17 ± 0.43 (0.96×) | 41.70 ± 0.44 (0.83×) | 38.44 ± 0.49 (0.90×) |
| jq/access/name/1t | ms | 46.57 ± 3.49 (0.91×) | 42.31 ± 5.53 (1.00×) | 42.16 ± 2.85 (1.00×) | 73.87 ± 7.49 (0.57×) | 45.03 ± 2.94 (0.94×) |
| jq/access/name/4t | ms | 18.82 ± 0.29 (0.87×) | 16.38 ± 0.24 (1.00×) | 17.20 ± 0.21 (0.95×) | 27.14 ± 0.47 (0.60×) | 17.75 ± 0.20 (0.92×) |
| jq/access/select/1t | ms | 70.88 ± 14.60 (0.64×) | 45.56 ± 1.68 (1.00×) | 50.56 ± 4.09 (0.90×) | 76.96 ± 3.79 (0.59×) | 51.14 ± 3.22 (0.89×) |
| jq/access/select/4t | ms | 22.35 ± 0.11 (0.89×) | 19.91 ± 0.15 (1.00×) | 20.37 ± 0.24 (0.98×) | 30.85 ± 0.24 (0.65×) | 20.67 ± 0.13 (0.96×) |
| jq/access/compact/1t | ms | 68.51 ± 1.33 (1.01×) | 68.92 ± 1.31 (1.00×) | 69.33 ± 0.31 (0.99×) | 95.83 ± 1.31 (0.72×) | 73.23 ± 0.87 (0.94×) |
| jq/access/compact/4t | ms | 29.32 ± 0.24 (1.02×) | 29.93 ± 0.22 (1.00×) | 29.62 ± 0.24 (1.01×) | 40.40 ± 0.33 (0.74×) | 30.43 ± 0.16 (0.98×) |
| jq/mixed/name/1t | ms | 6.53 ± 0.08 (0.97×) | 6.36 ± 0.11 (1.00×) | 6.27 ± 0.09 (1.01×) | 9.86 ± 0.24 (0.64×) | 6.46 ± 0.06 (0.98×) |
| jq/mixed/name/4t | ms | 3.54 ± 0.08 (1.11×) | 3.93 ± 0.10 (1.00×) | 3.55 ± 0.08 (1.11×) | 4.69 ± 0.06 (0.84×) | 3.42 ± 0.06 (1.15×) |
| jq/mixed/select/1t | ms | 12.74 ± 0.18 (0.92×) | 11.76 ± 0.36 (1.00×) | 11.29 ± 0.55 (1.04×) | 16.66 ± 0.98 (0.71×) | 11.64 ± 0.39 (1.01×) |
| jq/mixed/select/4t | ms | 4.12 ± 0.09 (1.08×) | 4.45 ± 0.05 (1.00×) | 3.94 ± 0.04 (1.13×) | 5.24 ± 0.08 (0.85×) | 3.82 ± 0.04 (1.17×) |
| jq/mixed/compact/1t | ms | 9.72 ± 0.05 (1.10×) | 10.72 ± 0.12 (1.00×) | 10.16 ± 0.10 (1.05×) | 13.15 ± 0.07 (0.81×) | 10.46 ± 0.12 (1.02×) |
| jq/mixed/compact/4t | ms | 4.86 ± 0.04 (1.17×) | 5.70 ± 0.04 (1.00×) | 5.11 ± 0.06 (1.11×) | 6.25 ± 0.06 (0.91×) | 5.07 ± 0.06 (1.12×) |
| jq/entries/compact/1t | ms | 25.66 ± 0.34 (1.34×) | 34.31 ± 0.48 (1.00×) | 26.20 ± 0.28 (1.31×) | 46.99 ± 0.28 (0.73×) | 40.16 ± 0.73 (0.85×) |
| jq/entries/entries/1t | ms | 25.67 ± 0.44 (1.32×) | 33.77 ± 0.38 (1.00×) | 25.75 ± 0.27 (1.31×) | 46.61 ± 0.38 (0.72×) | 39.78 ± 0.37 (0.85×) |
| jq/twitter/compact/1t | ms | 4.82 ± 0.27 (1.40×) | 6.75 ± 0.34 (1.00×) | 5.44 ± 0.35 (1.24×) | 7.51 ± 0.39 (0.90×) | 6.34 ± 0.27 (1.06×) |
| jq/citm_catalog/compact/1t | ms | 7.70 ± 0.37 (1.38×) | 10.62 ± 0.95 (1.00×) | 7.94 ± 0.79 (1.34×) | 13.55 ± 1.08 (0.78×) | 10.70 ± 0.91 (0.99×) |
| jq/canada/compact/1t | ms | 13.00 ± 0.14 (1.38×) | 17.97 ± 0.30 (1.00×) | 12.96 ± 0.24 (1.39×) | 21.90 ± 0.54 (0.82×) | 20.39 ± 0.36 (0.88×) |
| http/plaintext/1w | req/s | 1556013.41 ± 51059.88 (0.97×), p99 325.5 µs | 1604607.56 ± 27349.78 (1.00×), p99 319.6 µs | 1606209.97 ± 35239.95 (1.00×), p99 317.7 µs | 1400848.28 ± 32006.87 (0.87×), p99 356.9 µs | 1542291.89 ± 50549.96 (0.96×), p99 325.7 µs |
| http/json/1w | req/s | 1220557.96 ± 107205.11 (0.92×), p99 405.8 µs | 1329592.62 ± 153129.61 (1.00×), p99 364.6 µs | 1241454.59 ± 115503.10 (0.93×), p99 396.8 µs | 1145502.99 ± 88606.36 (0.86×), p99 437.5 µs | 1289103.28 ± 148143.15 (0.97×), p99 407.1 µs |
| http/health/1w | req/s | 42659.62 ± 1703.79 (0.99×), p99 28.7 µs | 43244.95 ± 1704.05 (1.00×), p99 27.9 µs | 41160.12 ± 3461.39 (0.95×), p99 28.3 µs | 42292.38 ± 2766.96 (0.98×), p99 28.2 µs | 41845.51 ± 3144.90 (0.97×), p99 28.4 µs |
| http/plaintext/4w | req/s | 3980121.53 ± 73577.43 (0.99×), p99 126.4 µs | 4015547.88 ± 82802.85 (1.00×), p99 124.7 µs | 4008671.16 ± 62907.83 (1.00×), p99 125.6 µs | 3995924.12 ± 78499.44 (1.00×), p99 141.5 µs | 3981978.12 ± 58039.21 (0.99×), p99 109.3 µs |
| http/json/4w | req/s | 3883688.60 ± 31661.19 (1.00×), p99 131.3 µs | 3875702.45 ± 41892.85 (1.00×), p99 130.4 µs | 3879517.72 ± 44040.08 (1.00×), p99 133.5 µs | 3830379.75 ± 74837.33 (0.99×), p99 129.7 µs | 3882715.39 ± 69509.33 (1.00×), p99 128.1 µs |
| http/health/4w | req/s | 33274.34 ± 244.92 (0.98×), p99 34.4 µs | 33890.06 ± 291.89 (1.00×), p99 33.4 µs | 33836.94 ± 294.88 (1.00×), p99 33.2 µs | 33729.14 ± 280.24 (1.00×), p99 33.2 µs | 33896.65 ± 390.82 (1.00×), p99 33.3 µs |
| btree/ycsb10m-u64 | ms | 7907.31 ± 19.30 (0.80×) | 6331.35 ± 23.56 (1.00×) | 7363.92 ± 13.77 (0.86×) | 8034.02 ± 19.02 (0.79×) | 6580.41 ± 18.89 (0.96×) |
| btree/ycsb10m-key16 | ms | 9420.97 ± 30.89 (0.80×) | 7503.90 ± 29.72 (1.00×) | 8792.13 ± 22.11 (0.85×) | 9912.97 ± 25.77 (0.76×) | 8137.62 ± 20.55 (0.92×) |
| bfs/rmat20-1t | ms | 295.26 ± 0.71 (0.97×) | 285.81 ± 1.03 (1.00×) | 257.06 ± 1.16 (1.11×) | 406.01 ± 2.11 (0.70×) | 333.30 ± 1.70 (0.86×) |
| bfs/rmat20-4t | ms | 263.37 ± 2.97 (0.93×) | 245.76 ± 2.93 (1.00×) | 225.99 ± 2.34 (1.09×) | 400.15 ± 12.92 (0.61×) | 291.18 ± 4.58 (0.84×) |
| raster2d/tiger | ms | 26.43 ± 0.09 (1.43×) | 37.88 ± 0.05 (1.00×) | 37.14 ± 0.06 (1.02×) | 29.28 ± 0.20 (1.29×) | 21.31 ± 0.04 (1.78×) |
| cdcl-sat/3col120_5_2 | ms | 222.20 ± 0.38 (0.97×) | 214.99 ± 0.67 (1.00×) | 222.36 ± 1.12 (0.97×) | 229.53 ± 0.35 (0.94×) | 212.81 ± 0.23 (1.01×) |
| cdcl-sat/3col160_5_6 | ms | 114.14 ± 0.25 (0.97×) | 110.19 ± 0.16 (1.00×) | 115.08 ± 0.20 (0.96×) | 118.16 ± 0.12 (0.93×) | 109.57 ± 0.23 (1.01×) |
| cdcl-sat/3col60_5_9 | ms | 2.59 ± 0.02 (1.17×) | 3.04 ± 0.06 (1.00×) | 2.74 ± 0.03 (1.11×) | 2.64 ± 0.03 (1.15×) | 2.49 ± 0.05 (1.22×) |
| mini-wasm/coremark | ms | 75.32 ± 0.12 (1.08×) | 81.57 ± 0.16 (1.00×) | 67.09 ± 0.52 (1.22×) | 74.12 ± 0.18 (1.10×) | 65.66 ± 0.06 (1.24×) |
| mini-sql/tpch | ms | 94.11 ± 0.51 (0.96×) | 89.98 ± 0.73 (1.00×) | 89.20 ± 0.84 (1.01×) | 119.66 ± 1.14 (0.75×) | 97.95 ± 0.81 (0.92×) |
| mini-uv/crates-10k | ms | 59.98 ± 0.24 (1.24×) | 74.24 ± 0.42 (1.00×) | 56.97 ± 0.31 (1.30×) | 78.12 ± 0.73 (0.95×) | 72.60 ± 0.45 (1.02×) |

Build cost and size (one release binary per configuration):

| Build | Clean s | One-file rebuild s | Stripped B | .text B |
|---|---:|---:|---:|---:|
| blood | 5.138 | 3.783 | 711200 | 565296 |
| cpp | 12.850 | 1.336 | 179952 | 158285 |
| rust | 8.088 | 4.630 | 540192 | 413503 |
| zig-safe | 32.099 | 19.468 | 585952 | 482298 |
| zig-fast | 33.817 | 16.463 | 394408 | 334091 |

## Execution and limits

The guest provided 8 virtual CPUs, 16 GiB RAM and Ubuntu 24.04.5 LTS.
It reported AMD EPYC, x86-64-v3 and Linux 6.18.59.
The [tool lock](env/tools.lock.json) includes Clang/LLD 21.1.8, Rust 1.94.1
(LLVM 21.1.8), Zig 0.14.1 and Blood 0.0.21. The launch policy and completed
collection are recorded [separately](results/20261224-linux-x86_64-v3/collection.json).

- Serial commands use CPU 2. Four-process NDJSON, four-thread BFS and
  four-worker HTTP use CPUs 0–3. HTTP clients use 4–7. File commands
  include input reads, startup, output and exit. HTTP excludes server
  startup. Four-worker health still uses only one connection.
- [Raw measurements](results/20261224-linux-x86_64-v3/samples.jsonl)
  include CPU time, faults, context switches and worker memory peaks.
  A sum of worker peaks need not occur at one instant. [Distributions](results/20261224-linux-x86_64-v3/summary.json)
  include IQR, minimum and maximum. No samples are trimmed.
- The [environment receipt](results/20261224-linux-x86_64-v3/env.json)
  includes full commands, build and input digests and separate profiles.
  The probe reported instructions, cycles and branch misses in user mode.
  LLC load misses were unavailable. Static symbol counts measure emitted
  code, not executed instructions.
- Each build time is a single observation for the combined application.
  The one-file rebuild changes the driver version, verified by execution.
  All benchmark samples use the original clean binary.
- Safety labels describe user code. Rust release arithmetic can wrap;
  Blood uses a worker pool for BFS. Multiple implementations can generate
  different code from the same algorithm. See [the alignment notes](SPEC/alignment.md).

## Workloads

| ID | What is measured | Independent check |
|---|---|---|
| [zlib](SPEC/01-zlib.md) | gzip inflate, Silesia and synthetic | Raw files and Python gzip |
| [jq](SPEC/02-jq.md) | Tape parser, four filters, single process and four shards | Image-pinned jq on the unsplit input |
| [http](SPEC/03-http.md) | Loopback epoll HTTP/1.1 with one or four workers | Byte oracle, slow readers, malformed requests and pipelining |
| [btree](SPEC/04-btree.md) | Build, read, update, scan and delete 10M keys at two widths | Direct-address trace replay |
| [bfs](SPEC/05-bfs.md) | Four R-MAT roots, push/pull on one and four threads | FIFO traversal, full level histograms |
| [raster2d](SPEC/06-raster2d.md) | Cubic paths, fill coverage and RGBA compositing | Integer Bernstein reference, full frame |
| [cdcl-sat](SPEC/07-cdcl-sat.md) | Parse and solve three SAT Competition coloring instances | Original clauses for SAT, RUP proof for UNSAT |
| [mini-wasm](SPEC/08-mini-wasm.md) | Validate, lower and interpret an MVP CoreMark module | Binary spec assertions, V8 return value and full exported memory |
| [mini-sql](SPEC/09-mini-sql.md) | Build column indexes, parse and run four SF 0.1 queries | SQLite over the same database and SQL text |
| [mini-uv](SPEC/10-mini-uv.md) | Parse 10K packages, solve and emit 50 project lockfiles | Independent PubGrub implementation and boundary cases |

## Reproduce

To check the published run without compiling anything, use a full Git clone
and Python 3.11 or newer. The verifier reads the original Git tree as data,
checks the locks and raw samples and regenerates the report in memory.
It also checks the [static disassembly supplement](results/README.md#static-disassembly-supplements).

```sh
python3 -B harness/verify_results.py --git results/20261224-linux-x86_64-v3
```

For a fresh measurement on a native x86-64-v3 Linux host with Docker,
CPUs 0–7, 16 GiB of guest RAM and 64 GiB of writable storage, run:

```sh
python3 -B harness/reproduce.py results/20261224-linux-x86_64-v3 ./out
```

Choose a new destination. This builds the image and runs the recorded
revision, including the original build order and workloads. Network access
is needed for image construction only. Reproduction checks inputs, tool
identities, applications, schedule and oracle digests; a different CPU or
host load can change timings. See the [image guide](env/README.md) and
[receipt format and CSV export](results/README.md).

To benchmark changes, commit them and build both image layers as described
in the image guide. Use `harness/sandbox_run.sh ./out` to run HEAD or
`harness/sandbox_run.sh ./subset 15 mini-wasm mini-sql mini-uv` for a subset.
Set `LANGBENCH_IMAGE_ID=sha256:...` to require a particular image ID.
The public run used the same installer, locked inputs and an independent
offline guest backend. Docker was additionally tested on the subsystem
pilot; those measurements stay separate.

For an isolated VM or another backend set `LANGBENCH_ADAPTER` to the path of
an executable accepting `REPO REVISION OUTPUT ROUNDS [WORKLOAD ...]`. It must
start one fresh, network-disabled guest from the locked image, upload the exact
Git archive, set `LANGBENCH_NETWORK=offline`, and run
`python3 -Bu harness/run_all.py --revision REVISION --rounds ROUNDS` with optional
`--workloads ...`. Copy the four receipts and SHA256SUMS from `out/`, check
the guest command status and hashes, destroy the instance even on error, and
return nonzero if any step fails. The launcher replays the summary and report
from the returned samples and verifies all five file roles.

Language adapters live in [harness/plugins](harness/plugins/). A plugin exposes
a variant-to-safety mapping and a build plan, and supplies a driver implementing
`EXE WORKLOAD MODE FILE [FILE ...]`. Each new language provides its own sources
beside the others. Run three or five complete rotations for any plugin count.
