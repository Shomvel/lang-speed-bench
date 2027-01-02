# mini-uv — implementation references

The [resolver contract](../../../SPEC/10-mini-uv.md#format-and-algorithm)
fixes the input grammar, finite version sets, PubGrub decisions, conflict
resolution and the order in which the solver emits lockfile entries.

## Upstream examples

These links compare uv 0.8.22 and pubgrub-rs 0.4.0. Similarity here
does not establish where a particular implementation choice originated.

| Source | What to compare | Boundary |
|---|---|---|
| [Astral uv · `ResolverState::solve`](https://github.com/astral-sh/uv/blob/ade2bdbd2a58c303b23976be3649ac1ed8796716/crates/uv-resolver/src/resolver/mod.rs#L315-L418) | Follow `unit_propagation` through conflict tracking to `pick_highest_priority_pkg`. | uv can reprioritize packages and prefetch metadata. mini-uv uses a frozen index and always selects the first unresolved required name in byte order. |
| [pubgrub-rs · `State::unit_propagation`](https://github.com/pubgrub-rs/pubgrub/blob/4bfc7557594df8df00d2087a2618cbc299eccc9f/src/internal/core.rs#L166-L208) | Visit incompatibilities indexed by the affected package and record the cause of each forced change. | The crate queues packages. The benchmark queues clause IDs and replays all clauses after a backjump. |
| [pubgrub-rs · `Incompatibility::prior_cause`](https://github.com/pubgrub-rs/pubgrub/blob/4bfc7557594df8df00d2087a2618cbc299eccc9f/src/internal/incompatibility.rs#L211-L236) | Union the two terms for the pivot package, omitting a universal result. Intersect shared terms for every other package. | The crate merges generic terms. Here each term fits in one 64-bit mask, including an absence bit. |
| [pubgrub-rs · `State::conflict_resolution`](https://github.com/pubgrub-rs/pubgrub/blob/4bfc7557594df8df00d2087a2618cbc299eccc9f/src/internal/core.rs#L278-L322) | Use the latest satisfier and the highest remaining decision level to decide whether to derive another cause or backtrack. | mini-uv only needs a solution or `!`; it does not build a diagnostic explanation for the user. |

## In this repository

A package can have up to 62 releases. Bit zero denotes absence; release
index zero uses bit one. For example, mask `0b1010` allows releases zero
and two and requires the package to be present. All four ports select
release two in that case.

| Language | Source | Implementation choice |
|---|---|---|
| C++ | [`Trail::choose` / `highest`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-uv/cpp/trail.hpp#L56-L70) · [`Solver::resolve_conflict`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-uv/cpp/solver.hpp#L87-L120) | Skip touched IDs no smaller than the best so far. Use `std::bit_width` for the release index and reserve the replay vector for all clauses plus any learned clause. |
| Rust | [`Trail::highest`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-uv/rust/trail.rs#L87-L105) · [`Solver::derive`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-uv/rust/solver.rs#L98-L129) | Use `leading_zeros` on the domain. Update conflict masks in a reusable `Vec`, removing the pivot only when its union spans the package universe. |
| Zig | [`Trail.highest`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-uv/zig/trail.zig#L88-L100) · [`Index.linkSpan`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-uv/zig/index.zig#L63-L92) | Use `@clz` for release selection. For `*`, clear the absence bit in the precomputed universe. For an interval, stop scanning sorted releases at its upper bound. |
| Blood | [`choose` / `highest`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-uv/blood/trail.blood#L72-L95) · [`resolve_conflict`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/subsystems/mini-uv/blood/solver.blood#L112-L150) | Shift away the absence bit and find the highest set bit in six steps. Reuse the pending vector and reserve space before replay. |

## Checks and evidence

The [separate Rust oracle](oracle/src/main.rs) depends on
[`pubgrub = "=0.4.0"`](oracle/Cargo.toml). It parses requirements with
`semver`, represents matching releases with `Ranges<u32>`, gives smaller
package IDs higher priority via `Reverse`, and calls
[`pubgrub::resolve`](https://github.com/pubgrub-rs/pubgrub/blob/4bfc7557594df8df00d2087a2618cbc299eccc9f/src/solver.rs#L135-L154).
It emits dependencies first by scanning an ordered map of remaining
packages. All four language implementations use their own solvers.

[bench.py](bench.py) verifies the frozen inputs and expected lockfile bytes
for `crates-100`, `pypi-100`, `pypi-backtrack` and the untimed `boundary`
case. The `invalid` case must reject `^01`. [check.py](check.py) also
exercises index growth, invalid names and comparator syntax.

[Earlier diagnostics](../../../results/diagnostics/implementation/README.md)
used `crates-10k` and changed several parts of the program at once.
They do not measure the individual choices above on the three current inputs.
