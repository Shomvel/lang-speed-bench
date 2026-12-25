# Work alignment in runtime-v1

These are untimed checks on temporary copies of
[`c9513a7`](https://github.com/Shomvel/lang-speed-bench/tree/c9513a71778aa9937282054a6cb81cf96e490c07).
The patches add event records **after** the ordinary output. No trace hook,
trace buffer or event digest is part of the scored programs. The references
are the [paired-v2 native traces](../paired-v2/traces/).

From a full clone, with Python 3.12+, Git, Go 1.25.4, JDK 25.0.1, Node
22.21.1 and Bun 1.3.11 on PATH:

```sh
python3 -B results/diagnostics/runtime-v1/replay.py
```

Pass `mini-wasm` or `btree` to check just one workload. The script exports
the pinned Git revision, applies the patches, builds the five configurations
with their own drivers and removes all temporary files. The original
diagnostics ran on macOS arm64, with the x86-only Go target omitted. No
network, Linux sandbox or unpublished data is required.

| Check | Observed across Go, Java, Node, Bun and Bun standalone |
|---|---|
| Wasm spec | 18,903 status/value records per build; all 172 MVP opcodes seen by the decoder |
| Wasm CoreMark | 65,570 ordinary output bytes and 14,922,339 matching 8-byte events per build; 56 opcodes executed |
| B+ tree | 18 inputs × 2 key widths × 5 builds = 180 successful commands; 3,305,855 matching 16-byte events counting each input once |

The [Wasm patch](wasm-trace.patch) marks opcodes at decode and records
opcode, incremented program counter, stack height and frame depth after
fetch, before dispatch. It maps function-local PCs to the shared code
address space in load order. The CoreMark bytes match across all five
builds and their SHA-256 is
`2abd3b3d03814b00e40bc1dd7b18a833bcc892a2e7792ef6621a52fc71030a91`.
The [per-opcode counts](../implementation/wasm-opcodes.csv) also match.
The trace does not contain operand values or intermediate memory states.

The [B+ tree patch](btree-trace.patch) uses the existing
[20 tags and payloads](../implementation/btree-structure.md). For each
input, both key widths produce the independent oracle's 56 bytes and
the ten event streams match byte for byte. The check compares their
hashes and tag counts against [the native CSV](../implementation/btree-structure.csv),
including 3,605 splits, 1,283 merges and 2,279,206 values folded by scans
across the 18 inputs. These tests cover up to 12,000 initial keys, not the
timed ten-million-key data. They compare returned search slots, not
the number of comparisons made inside binary search.

## Java on GraalVM Native Image

[36-case report](graalvm/report.md) · [Raw data](graalvm/) ·
[Measured source](https://github.com/Shomvel/lang-speed-bench/tree/6cadc61eb7eacba318e70ad83c0512a2b00990f9)

In a separate offline Linux x86-64-v3 guest, both builds passed 98 checks
(26 expected rejections). They ran 1,080 pairs across ten workloads. The
median time to launch, print the build ID and exit fell from **33.808 ms**
to **3.593 ms**. Generating the 15.44 MiB Native Image took an additional
28.123 s after the 1.280 s JAR build. The JAR is 87,346 bytes without the
JVM; the ELF includes the native runtime and uses system libc and libz.
The Inflate workload still implements its own decoder and CRC.

Native Image had lower median peak RSS on all 36 cases. Of the 23 cases
that passed the stability filters, it was faster on 20, including 12 JSON
cases and mini-SQL (3.78×). HotSpot was faster on Silesia Inflate and both
ten-million-key trees. The other 13 cases retain their measurements but
no ratio. Five of six HTTP cases had unstable batch p99. These counts give
more weight to workloads with many cases and do not rank the two systems
overall or predict steady-state JVM performance.

Replay the collected results without a JVM, compiler or network:

```sh
python3 -B results/diagnostics/runtime-v1/graalvm.py --verify --out results/diagnostics/runtime-v1/graalvm
```

### Repeating the experiment

[`graalvm.py`](graalvm.py) is a separate, two-way diagnostic. It builds the
standard Java driver once with the [locked Temurin JDK](../../../env/runtimes.lock.json).
One side launches that JAR on HotSpot; the other passes the same file to
GraalVM Community Native Image, with no fallback and no profile training:

```sh
native-image --no-fallback -O2 -march=x86-64-v3 --parallelism=8 -J-Xmx8g -jar java.jar bench-native
java -Xmx6g -jar java.jar --build-id
./bench-native -Xmx6g --build-id
```

Both use a single shell `exec` wrapper, the same 6 GiB maximum heap and
the workload's usual CPU mask. The build's 8 GiB limit is for the image
builder. The ELF includes its own runtime and does not require a JVM.
The guest checks its dynamic dependencies and verifies that the JAR did
not change during compilation.

Provision the [full Linux environment](../../../env/README.md) with the
[Community 25.0.1 Linux x64 archive](https://github.com/graalvm/graalvm-ce-builds/releases/download/jdk-25.0.1/graalvm-community-jdk-25.0.1_linux-x64_bin.tar.gz)
(SHA-256 `01e39fe1a87f28b842a3e4e3b77be9b544dca3a58fa6e93b924a6106c8bac7fb`)
unpacked under `/opt/langbench/runtimes/graalvm`. Install Ubuntu Noble's
`zlib1g-dev` matching the locked `zlib1g` (`1:1.3.dfsg-3.1ubuntu2.3`).
Run from the measured source tree in a fresh, offline guest, as the
unprivileged benchmark user. The launcher sets `LANGBENCH_NETWORK=offline`
and provides the full source commit as `REVISION`.

```sh
export JAVA_HOME=/opt/langbench/runtimes/jdk
export GRAALVM_HOME=/opt/langbench/runtimes/graalvm
export PATH="$JAVA_HOME/bin:$PATH"
python3 -Bu results/diagnostics/runtime-v1/graalvm.py --revision "$REVISION" --out out
python3 -B results/diagnostics/runtime-v1/graalvm.py --verify --out out
```

The last command only needs Python and the checkout. It checks file
hashes, the oracle manifest and the round schedule, and recomputes the
summary and report from the raw observations. The startup test measures
a fresh process through exit for `--build-id` on CPU 2 with warm file
caches. It includes Python launch and capture overhead. It is separate
from all 36 workload cases.

For each case the diagnostic discards two warmups and records 30 pairs
with balanced positions. It uses the [runtime-v1](../../../SPEC/runtimes.md)
CPU probes, HTTP windows and stability filters. It omits hardware profiles
and the additional BFS timing block. Compare only within this guest; the
diagnostic contributes no samples to the ten-build comparison.
