# Frozen Linux environment

Build from the **repository root** on a native x86-64-v3 host. The build needs
network access. The resulting image contains both the public inputs and the
locked Rust HTTP dependencies. Do not benchmark under CPU emulation.

```sh
docker build --platform linux/amd64 -f env/Dockerfile -t lang-speed-bench:v1 .
docker build --platform linux/amd64 -f env/extras.Dockerfile -t lang-speed-bench:full .
docker run --rm --network=none --cpuset-cpus=0-7 --memory=16g \
  -v "$PWD:/src:ro" -w /src lang-speed-bench:full python3 -B env/verify.py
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

The launcher must isolate networking. A guest's route table is not evidence
that the host blocks egress. The guest records the launcher's
`LANGBENCH_NETWORK` declaration and checks the image against the checkout,
the installed tools against the lock and each input against its published
SHA-256. It also checks CPU features, affinity and effective cgroup limits.
Provision CPUs 0–7, 16 GiB of RAM and 64 GiB of writable storage. The
preflight allows for kernel reservations and filesystem metadata.

A failed hardware-counter probe is recorded in `perf.diagnostic`. It does
not invalidate the environment; the harness then uses static disassembly.
`--tools-only` skips the dataset and final image checks for development.
`--capture` only prints candidate fingerprints for a deliberate toolchain
update. Inspect those independently; never refresh locks as part of a run.
