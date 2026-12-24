# lang-speed-bench

**Aligned Native** compares four languages across ten workloads on Linux
x86-64-v3. The algorithm, inputs, operations and required output are fixed.
Each language can use its own types, standard containers and control flow.
C++ is the reference. Rust and Blood each have one release configuration;
Zig runs the same source with safety checks both on and off.

[Historical v1 report](results/20261224-linux-x86_64-v3-paired-v1/report.md) · [Raw data](results/20261224-linux-x86_64-v3-paired-v1/) · [Reproduce](#reproduce) ·
[Rules](SPEC/rules.md) · [Fairness](SPEC/fairness.md) ·
[Implementation notes](SPEC/alignment.md) · [All runs](results/README.md)

## Current protocol · paired v2

[Paired v2](SPEC/rules.md#paired-comparisons-paired-v2) checks every
worker CPU, latency variability and process startup before reporting a
ratio. It uses the same CPU budget and no DWARF for all five builds.
See [what v1 missed](SPEC/fairness.md#what-paired-v1-missed): 31 more
historical ratios hit a new limit, including Zig Fast on Silesia.

## Historical results · paired v1

One offline guest built [the measured revision](https://github.com/Shomvel/lang-speed-bench/tree/43316d3d789d64cadabe8f345751bb1e6c438ffc).
Every build passed **98 independent checks**, including 26 expected
rejections. For each of 36 cases the harness discarded two warmups per
build, then collected 25 rounds with balanced execution order. All
**4,500 samples** are retained.

Read each cell as **median ± median absolute deviation (MAD)**. A ratio
above 1 favors the candidate. We take the median of same-round ratios:
C++ time / candidate time for file commands, candidate rate / C++ rate
for HTTP. The ratio can differ from
dividing the displayed medians. HTTP p99 is the median of 25 separately
measured batch p99s (16 requests for plaintext and JSON, one for health).

The [sensitivity rules](SPEC/rules.md#paired-comparisons-paired-v1)
withheld **27 of 144** comparisons against C++ (20 `split`, 14 `spread`, 3 `drift`; flags
can overlap). A flag replaces the ratio but leaves the measurements visible.
`split` marks separated observations, `spread` variable pairs, `drift`
disagreement with the ratio of medians, and `probe` a split in core-speed
probes. `client` and `load` mark high client CPU and low server CPU. The
probes do not measure clock frequency directly. For checks on the order of
the rounds, see [sensitivity to round order](results/README.md#sensitivity-to-round-order).
Seventeen rows come from the JSON workload. A win count would give
that workload disproportionate weight.

This table records the old implementation and v1 policy only. The v1
probe check missed gradual variation and did not cover HTTP or parallel
commands. Do not interpret this table as a result for the current sources.

| Case | Unit | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---|---:|---:|---:|---:|---:|
| zlib/silesia | ms | 1424.70 ± 127.41 (split) | 1361.76 ± 88.86 (1.00×) | 1478.95 ± 181.26 (split, drift) | 1459.74 ± 117.66 (split) | 1392.84 ± 96.69 (0.99×) |
| zlib/synthetic | ms | 22.47 ± 0.07 (1.03×) | 23.06 ± 0.15 (1.00×) | 23.30 ± 0.20 (0.99×) | 23.66 ± 0.16 (0.98×) | 22.78 ± 0.09 (1.01×) |
| jq/access/name/1t | ms | 29.26 ± 0.22 (1.17×) | 34.27 ± 0.52 (1.00×) | 31.36 ± 0.23 (1.10×) | 45.23 ± 0.44 (0.76×) | 29.57 ± 0.37 (1.16×) |
| jq/access/name/4t | ms | 8.31 ± 0.16 (1.21×) | 10.17 ± 0.17 (1.00×) | 9.15 ± 0.23 (1.12×) | 12.35 ± 0.21 (0.82×) | 8.33 ± 0.13 (1.22×) |
| jq/access/select/1t | ms | 35.75 ± 0.51 (1.15×) | 41.38 ± 0.75 (1.00×) | 38.32 ± 0.54 (1.07×) | 51.17 ± 0.80 (0.81×) | 35.58 ± 0.28 (1.16×) |
| jq/access/select/4t | ms | 9.72 ± 0.14 (1.19×) | 11.60 ± 0.16 (1.00×) | 10.51 ± 0.16 (1.10×) | 13.53 ± 0.14 (0.85×) | 9.62 ± 0.11 (1.20×) |
| jq/access/compact/1t | ms | 52.03 ± 0.42 (1.15×) | 60.24 ± 0.98 (1.00×) | 57.48 ± 0.23 (1.05×) | 63.05 ± 0.79 (0.96×) | 54.85 ± 0.46 (1.09×) |
| jq/access/compact/4t | ms | 14.93 ± 0.86 (spread) | 17.38 ± 1.03 (1.00×) | 16.42 ± 0.76 (spread) | 17.59 ± 0.76 (1.00×) | 15.11 ± 0.70 (1.15×) |
| jq/mixed/name/1t | ms | 4.59 ± 0.04 (1.27×) | 5.86 ± 0.07 (1.00×) | 5.22 ± 0.08 (1.12×) | 6.93 ± 0.05 (0.84×) | 4.60 ± 0.04 (1.27×) |
| jq/mixed/name/4t | ms | 1.93 ± 0.04 (1.40×) | 2.73 ± 0.06 (1.00×) | 2.21 ± 0.04 (1.22×) | 2.50 ± 0.03 (1.08×) | 1.90 ± 0.04 (1.42×) |
| jq/mixed/select/1t | ms | 5.29 ± 0.05 (1.26×) | 6.70 ± 0.11 (1.00×) | 5.87 ± 0.06 (1.13×) | 7.59 ± 0.09 (0.87×) | 5.23 ± 0.05 (1.28×) |
| jq/mixed/select/4t | ms | 2.59 ± 0.38 (spread) | 3.75 ± 0.48 (1.00×) | 3.07 ± 0.37 (spread) | 3.54 ± 0.55 (split) | 2.74 ± 0.40 (split, spread) |
| jq/mixed/compact/1t | ms | 7.60 ± 0.07 (1.25×) | 9.49 ± 0.07 (1.00×) | 8.73 ± 0.06 (1.08×) | 9.27 ± 0.08 (1.02×) | 8.14 ± 0.04 (1.16×) |
| jq/mixed/compact/4t | ms | 2.72 ± 0.08 (1.35×) | 3.69 ± 0.09 (1.00×) | 3.09 ± 0.07 (1.20×) | 3.14 ± 0.09 (1.18×) | 2.80 ± 0.04 (1.33×) |
| jq/entries/compact/1t | ms | 13.68 ± 0.13 (1.15×) | 15.92 ± 0.19 (1.00×) | 15.12 ± 0.15 (1.05×) | 17.81 ± 0.12 (0.89×) | 13.86 ± 0.14 (1.14×) |
| jq/entries/entries/1t | ms | 13.50 ± 0.10 (1.16×) | 15.70 ± 0.18 (1.00×) | 14.81 ± 0.10 (1.05×) | 17.53 ± 0.13 (0.89×) | 13.54 ± 0.10 (1.16×) |
| jq/twitter/compact/1t | ms | 2.90 ± 0.03 (1.30×) | 3.78 ± 0.07 (1.00×) | 3.36 ± 0.07 (1.13×) | 4.56 ± 0.07 (0.83×) | 3.04 ± 0.05 (1.24×) |
| jq/citm_catalog/compact/1t | ms | 4.36 ± 0.06 (1.23×) | 5.32 ± 0.07 (1.00×) | 4.75 ± 0.05 (1.12×) | 8.83 ± 0.21 (0.61×) | 4.43 ± 0.04 (1.20×) |
| jq/canada/compact/1t | ms | 7.68 ± 0.13 (1.18×) | 9.04 ± 0.08 (1.00×) | 8.38 ± 0.11 (1.08×) | 11.56 ± 0.38 (0.79×) | 7.64 ± 0.14 (1.18×) |
| http/plaintext/1w | req/s | 1581072.00 ± 44592.00 (0.95×), p99 834.4 µs | 1623472.00 ± 62528.00 (1.00×), p99 779.7 µs | 1637424.00 ± 40784.00 (1.02×), p99 757.2 µs | 1572608.00 ± 69616.00 (0.97×), p99 786.4 µs | 1512928.00 ± 41328.00 (0.94×), p99 823.6 µs |
| http/json/1w | req/s | 1603728.00 ± 16416.00 (0.97×), p99 679.8 µs | 1662000.00 ± 12512.00 (1.00×), p99 676.3 µs | 1640976.00 ± 19584.00 (0.99×), p99 724.7 µs | 1580864.00 ± 16752.00 (0.95×), p99 708.7 µs | 1616656.00 ± 18720.00 (0.97×), p99 690.4 µs |
| http/health/1w | req/s | 37974.50 ± 1039.50 (split, spread), p99 33.5 µs | 39329.50 ± 951.50 (1.00×), p99 32.9 µs | 39412.50 ± 1582.00 (spread), p99 32.8 µs | 38594.00 ± 593.00 (1.00×), p99 33.1 µs | 38381.00 ± 613.50 (split), p99 33.0 µs |
| http/plaintext/4w | req/s | 5100992.00 ± 578256.00 (split), p99 652.7 µs | 5193168.00 ± 578832.00 (split), p99 828.4 µs | 5183632.00 ± 540080.00 (split, spread), p99 527.5 µs | 5219520.00 ± 612240.00 (split), p99 549.6 µs | 5047968.00 ± 505456.00 (split), p99 606.4 µs |
| http/json/4w | req/s | 6232288.00 ± 119392.00 (split), p99 470.2 µs | 6480512.00 ± 106704.00 (split), p99 471.1 µs | 6394208.00 ± 100336.00 (split), p99 443.4 µs | 6134608.00 ± 99968.00 (split), p99 466.6 µs | 6244944.00 ± 69440.00 (split), p99 456.9 µs |
| http/health/4w | req/s | 39705.00 ± 2586.00 (split, spread, drift), p99 31.8 µs | 42938.50 ± 5327.50 (split), p99 32.8 µs | 43416.00 ± 5174.00 (split, spread), p99 27.8 µs | 47675.00 ± 6270.50 (split, spread, drift), p99 32.6 µs | 45244.00 ± 7272.00 (split, spread), p99 32.3 µs |
| btree/ycsb10m-u64 | ms | 7761.15 ± 140.22 (0.75×) | 5765.49 ± 89.61 (1.00×) | 7955.05 ± 171.17 (0.72×) | 6615.21 ± 189.18 (0.87×) | 6185.19 ± 103.22 (0.94×) |
| btree/ycsb10m-key16 | ms | 9576.50 ± 445.38 (0.84×) | 7813.54 ± 389.10 (1.00×) | 12363.02 ± 894.83 (split) | 8319.32 ± 483.24 (0.95×) | 8110.56 ± 524.43 (1.00×) |
| bfs/rmat20-1t | ms | 246.09 ± 2.51 (1.10×) | 271.37 ± 1.74 (1.00×) | 256.06 ± 1.48 (1.06×) | 293.00 ± 4.17 (0.93×) | 259.13 ± 1.85 (1.05×) |
| bfs/rmat20-4t | ms | 212.86 ± 3.96 (spread) | 239.31 ± 8.31 (1.00×) | 220.50 ± 2.36 (1.09×) | 254.90 ± 10.99 (0.92×) | 210.99 ± 3.10 (spread) |
| raster2d/tiger | ms | 26.42 ± 0.11 (1.00×) | 26.55 ± 0.14 (1.00×) | 30.36 ± 0.07 (0.87×) | 29.76 ± 0.16 (0.89×) | 19.79 ± 0.08 (1.34×) |
| cdcl-sat/3col120_5_2 | ms | 223.98 ± 1.26 (0.96×) | 214.32 ± 1.70 (1.00×) | 225.34 ± 2.11 (0.95×) | 229.74 ± 1.45 (0.93×) | 215.29 ± 1.42 (0.99×) |
| cdcl-sat/3col160_5_6 | ms | 114.41 ± 0.30 (0.95×) | 108.97 ± 0.30 (1.00×) | 115.68 ± 0.47 (0.94×) | 118.03 ± 0.72 (0.93×) | 109.89 ± 0.56 (0.99×) |
| cdcl-sat/3col60_5_9 | ms | 2.61 ± 0.03 (1.16×) | 3.03 ± 0.06 (1.00×) | 2.72 ± 0.02 (1.12×) | 2.64 ± 0.04 (1.15×) | 2.48 ± 0.04 (1.22×) |
| mini-wasm/coremark | ms | 61.71 ± 0.23 (0.80×) | 49.23 ± 0.50 (1.00×) | 49.27 ± 0.24 (1.00×) | 53.95 ± 0.63 (0.92×) | 53.62 ± 0.12 (0.92×) |
| mini-sql/tpch | ms | 95.93 ± 1.74 (0.84×) | 81.04 ± 1.06 (1.00×) | 90.49 ± 1.19 (0.89×) | 99.38 ± 2.06 (0.81×) | 85.92 ± 1.26 (0.94×) |
| mini-uv/crates-10k | ms | 55.97 ± 0.56 (1.08×) | 60.43 ± 0.25 (1.00×) | 54.11 ± 0.49 (1.12×) | 59.09 ± 0.38 (1.02×) | 55.99 ± 0.53 (1.08×) |

## Diagnostics

### HTTP load

For four-worker plaintext and JSON, median client use ranged from
2.75–2.94 cores and median server use from 3.94–3.96.
All ten build/route combinations met both CPU criteria. Nevertheless,
the C++ reference throughput split into distinct groups on all three
four-worker routes. We withhold all twelve comparisons, including health.
See [the round-by-round evidence](results/README.md#four-worker-http).

[Client calibration](results/diagnostics/http/) selected four client
threads, 64 connections and a 32-request throughput burst. The server
still buffers at most 16 replies. Each connection drains and checks one
final burst outside the rate. [Historical wrk measurements](results/20261224-linux-x86_64-v3/report.md)
used a different load.

HTTP CPU use in cores (median server / client). Server CPU includes setup and teardown and is divided by client wall time. Client CPU covers the two-second throughput window. Health uses one connection, even with four listeners.

| Case | blood [safe] | cpp [unchecked] | rust [safe] | zig-safe [safe] | zig-fast [unchecked] |
|---|---:|---:|---:|---:|---:|
| http/plaintext/1w | 0.99 / 0.80 | 0.99 / 0.82 | 0.99 / 0.83 | 0.99 / 0.82 | 0.99 / 0.79 |
| http/json/1w | 0.99 / 0.74 | 0.99 / 0.77 | 0.99 / 0.76 | 0.99 / 0.73 | 0.99 / 0.75 |
| http/health/1w | 0.53 / 0.54 | 0.52 / 0.55 | 0.52 / 0.55 | 0.52 / 0.54 | 0.52 / 0.54 |
| http/plaintext/4w | 3.94 / 2.81 | 3.96 / 2.94 | 3.95 / 2.86 | 3.95 / 2.86 | 3.95 / 2.75 |
| http/json/4w | 3.95 / 2.84 | 3.96 / 2.93 | 3.95 / 2.90 | 3.96 / 2.78 | 3.96 / 2.83 |
| http/health/4w | 0.53 / 0.54 | 0.53 / 0.56 | 0.54 / 0.56 | 0.55 / 0.56 | 0.54 / 0.57 |

### BFS traversal

The [thread traces](results/diagnostics/bfs/) show that the four-lane
implementations reuse their helpers. Blood also starts a runtime rescue
thread within the same four-CPU budget.

The unscored block below ran before the timed rotations. Its single-pass
commands took [1.57–1.77 times as long](results/README.md#bfs-measurement-blocks)
as the same commands in the later rotations. **Do not subtract these
decode times from the main table.**

All times below are in ms. Decode includes launch and one input read.
Each traversal column is the median of (eight passes − one pass) / 7
for all four roots, including per-root allocation and output.

| Build | Read + decode | Extra pass 1t | Extra pass 4t |
|---|---:|---:|---:|
| blood | 337.76 | 139.03 | 55.37 |
| cpp | 273.53 | 180.14 | 78.52 |
| rust | 303.73 | 139.34 | 59.86 |
| zig-safe | 266.39 | 165.35 | 52.81 |
| zig-fast | 272.77 | 140.07 | 57.39 |

### Build cost and size

One release binary per configuration:

| Build | Clean s | One-file rebuild s | Stripped B | .text B |
|---|---:|---:|---:|---:|
| blood | 4.927 | 3.373 | 728808 | 577952 |
| cpp | 10.171 | 1.234 | 184424 | 162749 |
| rust | 9.737 | 4.677 | 591392 | 458207 |
| zig-safe | 27.267 | 15.190 | 593560 | 488826 |
| zig-fast | 23.806 | 12.640 | 403288 | 341627 |

## Execution and limits

The guest reported AMD EPYC, Ubuntu 24.04.5 LTS, Linux 6.18.59,
8 virtual CPUs and 16 GiB of provisioned memory. The [tool lock](env/tools.lock.json)
pins Clang/LLD 21.1.8, Rust 1.94.1 (LLVM 21.1.8), Zig 0.14.1 and Blood
0.0.21. The [collection record](results/20261224-linux-x86_64-v3-paired-v1/collection.json)
ties the returned files to the uploaded revision.

- Serial file commands use CPU 2. Four-process NDJSON, four-lane BFS
  and four-worker HTTP use CPUs 0–3. Clients use 4–7. File times include
  launch, input, computation, output and exit. Startup can dominate short
  commands. HTTP throughput excludes server launch.
- [Raw samples](results/20261224-linux-x86_64-v3-paired-v1/samples.jsonl) record CPU time, faults, context
  switches and worker peaks. A sum of peaks need not occur at one instant.
  The [summary](results/20261224-linux-x86_64-v3-paired-v1/summary.json) includes IQR, range and both ratio
  estimators. Repeated rounds on one guest are not independent host runs.
- [Environment and build records](results/20261224-linux-x86_64-v3-paired-v1/env.json) contain commands,
  dependency and input checks, and 180 separate user-mode
  profiles (branch-misses, cycles, instructions). The guest did not support last-level cache
  misses, so the full event set is marked unavailable. Missing events
  are not zero. Static symbol sizes are not execution counts.
- Build and rebuild times are single observations for each combined
  executable. The rebuild changes an observable driver version; the
  workload runs use the clean binary. Safety labels describe user code.
  Rust release arithmetic can wrap. Blood and Zig Safe check overflow.
- The [same-guest implementation comparison](results/diagnostics/implementation/)
  covers 16 selected cases before and after the source changes. It includes
  regressions and reversals. Its timings are separate from this table.

## Workloads

| ID | What is measured | Independent check |
|---|---|---|
| [zlib](SPEC/01-zlib.md) | gzip inflate, Silesia and synthetic | Raw files and Python gzip |
| [jq](SPEC/02-jq.md) | Tape parser, four filters, single process and four shards | Image-pinned jq on the unsplit input |
| [http](SPEC/03-http.md) | Loopback epoll HTTP/1.1 with one or four workers | Byte oracle, slow readers, malformed requests and pipelining |
| [btree](SPEC/04-btree.md) | Build, read, update, scan and delete 10M keys at two widths | Direct-address trace replay |
| [bfs](SPEC/05-bfs.md) | Four R-MAT roots, push/pull with one or four traversal lanes | FIFO traversal, full level histograms |
| [raster2d](SPEC/06-raster2d.md) | Cubic paths, fill coverage and RGBA compositing | Integer Bernstein reference, full frame |
| [cdcl-sat](SPEC/07-cdcl-sat.md) | Parse and solve three SAT Competition coloring instances | Original clauses for SAT, RUP proof for UNSAT |
| [mini-wasm](SPEC/08-mini-wasm.md) | Validate, lower and interpret an MVP CoreMark module | Binary spec assertions, V8 return value and full exported memory |
| [mini-sql](SPEC/09-mini-sql.md) | Build column indexes, parse and run four SF 0.1 queries | SQLite over the same database and SQL text |
| [mini-uv](SPEC/10-mini-uv.md) | Parse 10K packages, solve and emit 50 project lockfiles | Independent PubGrub implementation and boundary cases |

## Reproduce

To check the published run without compiling anything, use a full Git clone
and Python 3.11 or newer. The verifier reads the original Git tree as data,
checks the locks and raw samples and regenerates the report in memory.
This needs the measured commit in your local Git history. Without it, omit
`--git` for a replay of just the archived measurements and summaries.

```sh
python3 -B harness/verify_results.py --git results/20261224-linux-x86_64-v3-paired-v1
```

For a fresh measurement on a native x86-64-v3 Linux host with Docker,
CPUs 0–7, 16 GiB of guest RAM and 64 GiB of writable storage, run:

```sh
python3 -B harness/reproduce.py results/20261224-linux-x86_64-v3-paired-v1 ./out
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
beside the others. The paired-v2 contract covers the five configurations
listed in the [rules](SPEC/rules.md). A new contender needs a corresponding
build plan, safety and dependency checks and a balanced schedule.
