# Frozen Linux environment

Pull the prebuilt GHCR image (recommended, avoids upstream mirror churn and
builds the exact frozen recipe via [`.github/workflows/image.yml`](../.github/workflows/image.yml)):

```sh
./bench image pull
```

Or build from the **repository root** on a native x86-64-v3 host (requires
network access). The resulting image contains both the public inputs and the
locked Rust HTTP dependencies. Do not benchmark under CPU emulation.

```sh
./bench image build
# Equivalent raw Docker commands:
docker build --platform linux/amd64 -f env/Dockerfile -t lang-speed-bench:v1 .
docker build --platform linux/amd64 -f env/extras.Dockerfile -t lang-speed-bench:full .
docker run --rm --network=none --cpuset-cpus=0-7 --memory=16g \
  -v "$PWD:/src:ro" -w /src lang-speed-bench:full python3 -B env/verify.py --runtimes
docker run --rm --network=none --cpuset-cpus=0-7 --memory=16g \
  -v "$PWD:/src:ro" -w /src lang-speed-bench:full python3 -B env/extras.py verify
```

The first stage installs Clang/LLD 21.1.8, Rust 1.94.1 (LLVM 21.1.8),
Zig 0.14.1 and Blood 0.0.21. The image digest pins Ubuntu 24.04 amd64.
The installer checks upstream archives against SHA-256 and uses signed
package indexes. The final stage checks the installed files against
[tools.lock.json](tools.lock.json) and prepares the pinned corpus. A
version string alone does not establish a match.

The second image layer prepares the additional fixtures: generated traces
and graphs, pinned competition formulas and vector paths, compressed binary
scripts, projected DBGen tables and a package-index snapshot. The references
for validation live outside contender code. `env/extras.py verify` reads and
checks the final bytes without fetching or generating anything. A subset is
also supported, for example `env/extras.py verify --only btree mini-uv` via
Python. See the individual specifications for upstream revisions, regeneration
instructions, expected outputs and the exact supported subsets.

The full layer also installs Go, Temurin, Node.js and Bun. The
[runtime lock](runtimes.lock.json) pins the four Linux amd64 archives and
eight installed files, including JVM modules and `libjvm.so`. The
[installer](install-runtimes.py) accepts `--archives DIR` for a guest
provisioned with the original archives offline. Place the `go`, `jdk`,
`node` and `bun` bin directories under `/opt/langbench/runtimes` first
on PATH as in [extras.Dockerfile](extras.Dockerfile).

`./bench run --runtimes --pull` selects
`full-recipe-<base SHA prefix>-rt-<runtime lock SHA prefix>`. The guest
checks the actual executables and records their versions and hashes.
If that tag is not yet published, or a local image predates the runtime
layer, run `./bench image build` and omit `--pull`. Native runs still work
with the original tools and fixtures.

The launcher must isolate networking. A guest's route table is not evidence
that the host blocks egress. The guest records the launcher's
`LANGBENCH_NETWORK` declaration and checks the image against the checkout,
the installed tools against the lock and each input against its published
SHA-256. It also checks CPU features, affinity and effective cgroup limits.
Provision CPUs 0–7, 16 GiB of RAM and 64 GiB of writable storage. The
preflight allows for kernel reservations and filesystem metadata.

A partial or failed hardware-counter probe is recorded in `perf.diagnostic`.
`perf.available` is true only if **all** requested events worked. The
harness profiles the events in `perf.supported` even when the full set is
unavailable. For example, a guest can count instructions, cycles and
branch misses without supporting last-level cache misses. A `:u` suffix
in the probe identifies user-mode counting. With no supported events the
profiles are empty. Static disassembly is collected independently for the
native and Go ELFs and is not a substitute for dynamic counts.

`--tools-only` skips the dataset and final image checks for development.
`--dev` keeps full toolchain and dataset verification while relaxing the
8-CPU / 16 GiB / 64 GiB production host minimums (used by `./bench dev` and CI).
`--capture` only prints candidate fingerprints for a deliberate toolchain
update. Inspect those independently; never refresh locks as part of a run.

## Independent Docker reproduction

Both Dockerfiles at `9392ed5` were built from the archived sources on
a native Linux x86-64 host. The default Docker bridge on that machine
was unavailable, so only the two **builds** used `--network=host`.
The experiment used the resulting image ID with
[`harness/reproduce.py`](../harness/reproduce.py) at `053257b`.
Inspection of the running container confirmed `--network=none`,
CPUs 0–7 and a 16 GiB memory and memory-plus-swap limit. The container
was removed after collection.

The [subsystem pilot](../results/20261224-linux-x86_64-v3-m4/report.md)
reproduced all 135 source fingerprints, 45 input hashes, tool pins, seven
checks per build and 225 scheduled samples. The Docker timings are
excluded from the published comparison. This is a cross-backend check
of the experiment, not an expectation of identical timing on other CPUs.
