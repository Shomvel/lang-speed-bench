# 10 · Package resolution with PubGrub

`mini-uv resolve` parses a compact JSON index, links dependencies, solves
50 independent projects and writes their lockfiles. One core; the entire
index is parsed once per invocation. Only the immutable index is shared
between projects. No registry, cache, network or external solver is used by
the measured implementations.

## Workload

The [snapshot](../workloads/subsystems/mini-uv/snapshot.py) projects public
package names, versions and dependency facts from the
[crates.io index](https://github.com/rust-lang/crates.io-index/tree/932b633f7ab29a4109a632f406d94c15d8169e57).
It contains 10,000 packages, 59,437 releases and 264,185 dependency edges.
It contains no crate sources. For each non-yanked stable release, retain
unconditional, nonoptional normal dependencies only, resolving aliases to
the package name. Skip releases with a repeated target, self-edge or
unsupported requirement. Retain the newest eligible patch on each of the
12 newest major/minor lines. Rank packages by incoming edges from the newest
eligible releases, breaking ties by name; greedily include complete transitive
closures over all retained versions that fit the budget.

The 50 names in [bench.py](../workloads/subsystems/mini-uv/bench.py) select
the newest retained manifests in name order. Their requirements are solved
as external roots. The sample mixes large graphs, backtracking and conflicts:
40 solutions and 10 no-solution results **on this projection**. Each package
may be installed at just one version. This is not a claim about installability
with Cargo, which supports additional versions, features and targets.

## Format and algorithm

The envelope is `[packages,projects]` with two nonempty arrays. Use compact
ASCII JSON with no whitespace, escapes or trailing newline. A package is
`[name,releases]`, a release `[version,dependencies]`, a project
`[name,version,dependencies]`, a dependency `[name,requirement]`. Names
contain one or more ASCII letters, digits, underscores or hyphens. Each
package table and dependency list must be strictly sorted by name in byte
order. Dependencies must link to a known package. Each package has 1–62
releases, strictly increasing in numeric version order.

Check name characters while scanning each token. To reduce the impact of
reallocating the large index vectors, set `b = min(input bytes, 24 MiB)`
and request initial capacities of `floor(b/512)` packages, `floor(b/96)`
releases and `floor(b/24)` edges. This estimates one dependency per 24
bytes and four dependencies per release. The cap limits the initial
request to at most 1,048,576 edges; it is **not** a limit on the index.
Keep the vectors growable and parse the input once. The 50 projects add
646 root edges to the 264,185 package edges, all in the same vector.

Versions are unsigned `major.minor.patch` with 1–8 digits per field and no
leading zeroes. Requirements use Cargo's stable-version semantics: `*`, or
a comma-separated conjunction of one- to three-field comparators with
operators `^` (default), `~`, `=`, `<`, `<=`, `>`, `>=`. For example
`^0.1` means `[0.1.0,0.2.0)` and `>1.2` starts at `1.3.0`. No prerelease
or build metadata. Binary-search the package table, intersect half-open
intervals and convert the matching versions to a 64-bit set. Bit 0 means
absence. An empty matching set is a valid unsatisfiable constraint.

Each solver uses the [PubGrub algorithm](https://github.com/dart-lang/pub/blob/master/doc/solver.md)
over finite domains. Root requirements forbid their complements. Expanding a
version adds an incompatibility for each pair of that version and the
complement of the dependency's set. Maintain inverted lists by package, a
stack of pending incompatibilities and a reversible trail with causes.
Perform unit propagation before selecting the lexicographically first
required unresolved package and its highest remaining version. Resolve a
conflict against the cause of its latest satisfier, unioning the pivot masks
(retaining any non-universal residual) and intersecting other shared terms.
Learn the resulting incompatibility, backjump to the highest remaining
decision level and replay the clauses. The replay knows the clause count:
reserve that many pending slots before filling them, or use a sized range.
An empty incompatibility proves
no solution.

Emit `# name@version` for each project, followed by `!` on failure to
resolve. Otherwise validate the reachable dependency closure and topologically
order it using reverse edges and a min-heap of ready names. A cycle in the
selected plan is invalid input. Emit each installed `name@version` followed
by its direct dependency labels in name order, separated by single spaces.
End a successful project with `.`. Every line ends in LF.

## Verification and reproduction

The timed input is 7,143,439 bytes; the expected lockfiles are 89,571 bytes.
The untimed `boundary` case covers a 62-release package, a nonchronological
backjump, empty roots and partial-version comparisons. `invalid` must reject
a leading zero in `^01`. SHA-256 locks for all fixtures are in `bench.py`.
For additional untimed checks, run
`python3 workloads/subsystems/mini-uv/check.py BIN [BIN ...]` from the
repository root. It resolves both ends of a dense index after the edge
vector grows and checks rejection of invalid names and comparators.
Offline preparation needs only Python. To independently verify the two
successful invocations from `workloads/subsystems/mini-uv`:

```sh
python3 bench.py > /tmp/mini-uv.json
python3 bench.py boundary > /tmp/mini-uv-boundary.json
cargo build --locked --release --manifest-path oracle/Cargo.toml
oracle/target/release/mini-uv-reference < /tmp/mini-uv.json > /tmp/mini-uv.lock
oracle/target/release/mini-uv-reference < /tmp/mini-uv-boundary.json > /tmp/mini-uv-boundary.lock
cmp oracle/pubgrub.lock /tmp/mini-uv.lock
cmp oracle/boundary.lock /tmp/mini-uv-boundary.lock
```

The separate reference uses Rust's `serde_json`, `semver` and `pubgrub` 0.4.0,
with reverse package-ID priority, highest release first and an ordered scan of
installable nodes. Its dependencies are pinned by `oracle/Cargo.lock`.

To regenerate the snapshot, download the
[pinned archive](https://codeload.github.com/rust-lang/crates.io-index/tar.gz/932b633f7ab29a4109a632f406d94c15d8169e57)
and run `python3 snapshot.py /path/to/index.tar.gz`. The generator checks
the revision prefix and SHA-256 of the uncompressed projection before writing
`snapshot.json.xz`; compression metadata need not match across hosts.
