# lang-speed-bench

A reproducible comparison of Blood, Rust, Zig and C++ on Linux x86-64-v3.
One Aligned Native track. Every build runs in the same isolated instance, on
the same cores, with independent byte-level correctness checks before timing.
This is a benchmark of these implementations and compilers on specific inputs.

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

HTTP throughput comes from wrk. A second client measures p99 with the same
concurrency and pipeline depth, verifying every response. It reports latency
per batch of 16 for plaintext and JSON, and per request for health. See the
HTTP specification for the reason the wrk latency histogram is excluded.

## First milestone: DEFLATE inflate

[15-round report and raw receipts](results/20261224-linux-x86_64-v3-m1/report.md)
· [Rules](SPEC/rules.md) · [Algorithm](SPEC/01-zlib.md) · [Environment](env/README.md)

The pilot covers all 12 Silesia files and four synthetic streams. It does not
rank other workloads. Each output was checked against Python gzip and the raw
input individually and in batches, with four additional positive and four
negative fixtures. See `env.json` for the exact commit, commands, build hashes,
resource checks, oracle receipts and separate PMU / static instruction data.
Blood uses `--symbols` to inspect the measured executable. The static counts
are for matching emitted symbols, not inlined code. The `vmhwm_kib` sample is
the observed peak of the guest process; Linux wait4's `maxrss_kib` also includes
the inherited pre-exec footprint and is not a substitute for it.

## Reproduce

On a native x86-64-v3 Linux host with Docker, 8 CPUs numbered 0–7, 16 GiB RAM,
64 GiB writable disk, Git, and Python 3.11+, run from the checkout root:

```sh
docker build --platform linux/amd64 -f env/Dockerfile -t lang-speed-bench:v1 .
docker build --platform linux/amd64 -f env/extras.Dockerfile -t lang-speed-bench:full .
harness/sandbox_run.sh ./out 15
python3 -B harness/verify_results.py results/20261224-linux-x86_64-v3-m1
```

Only the image build downloads data. Timing uses an offline container and
the committed tree at HEAD. Select an unused output directory. Omit all
arguments after the directory for a 25-round run of all workloads.
Set `LANGBENCH_IMAGE_ID=sha256:...` to additionally
lock the local image identity. The runner verifies tools and inputs, performs
two discarded warmups per case and variant, rotates the order every round,
and retains every measured sample. The one-file rebuild changes the driver's
observable version from v1 to v2. The original clean executable is measured.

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
