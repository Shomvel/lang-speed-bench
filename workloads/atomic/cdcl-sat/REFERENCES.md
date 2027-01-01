# cdcl-sat — implementation references

The [frozen algorithm](../../../SPEC/07-cdcl-sat.md#frozen-algorithm) solves
DIMACS formulas with FIFO propagation, two watched literals per nonunit
clause, first-UIP learning, integer VSIDS and fixed restart and compaction
intervals.

## Upstream examples

Compare how each solver handles one operation. These links document
similarities and differences, not a history of which code was ported.

| Source | What to compare | Boundary |
|---|---|---|
| [Kissat 4.0.5 · `PROPAGATE_LITERAL`](https://github.com/arminbiere/kissat/blob/33c079a734580d31b0b11ed1552e7579b00ffe95/src/proplit.h#L34-L113) | Read a literal value once, skip satisfied watches and handle binary clauses without searching for a replacement. | Kissat stores a blocking literal and a binary flag in the watch. Here even a binary clause has an arena record, and the other watch comes from that record. |
| [CaDiCaL 2.2.1 · `Internal::propagate`](https://github.com/arminbiere/cadical/blob/4198d817d0dcde5b1240eefbff70b555b7df2af9/src/propagate.cpp#L316-L365) | Check the other watch before looking for a nonfalse replacement. | CaDiCaL searches from a saved position and wraps around. Here the search always starts at index 2; changing that order can change later propagation. |
| [MiniSat 2.2.0 · `Solver::analyze`](https://github.com/niklasso/minisat/blob/eb01ad68b75bb3b34ff8657c37ad6a31faae0fc3/core/Solver.cc#L264-L332) | Count unresolved variables at the current decision level, walk the trail backwards through reasons, then negate the last pivot into slot 0. | The benchmark uses conflict stamps and omits MiniSat's optional learned-clause minimization. |
| [Varisat 0.2.1 · `Vsids::bump`, `decay`, `make_available`](https://github.com/jix/varisat/blob/5ab4f38511e428be887424a0bfb123b64f5835a5/varisat/src/decision/vsids.rs#L78-L138) | Use a position table to sift a bumped variable up or reinsert a missing variable. | Varisat scales the floating-point bump. Here each bump adds 65,536 and every 32 conflicts all scores halve before a bottom-up heap rebuild. |

## In this repository

An [arena record](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/cpp/main.cpp#L142-L158) holds the length, two next links
and the literals. A watch encodes twice the record offset plus its slot.
When a watch moves, the solver splices it out of the old list and inserts it
at the head of the new one. All four ports cache the other literal's value
and only search the remaining literals if the clause length exceeds two.

| Language | Source | Implementation choice |
|---|---|---|
| C++ | [`Solver::key`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/cpp/main.cpp#L54-L67) and [`Solver::propagate`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/cpp/main.cpp#L160-L197) | Reserve the arena and trail up front. Use spans over arena words, list heads and signed byte values while moving watches. |
| Rust | [`Solver::propagate`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/rust/main.rs#L182-L237) | Borrow the solver fields separately, search the clause suffix with `position`, and write an implied assignment using the cached decision level. |
| Zig | [`Solver.init`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/zig/main.zig#L53-L77), [`assign`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/zig/main.zig#L171-L179) and [`propagate`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/zig/main.zig#L215-L257) | Reserve one trail slot per variable. Since a variable can appear on the trail only once at a time, `appendAssumeCapacity` needs no allocation during propagation. |
| Blood | [`Solver.assign`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/blood/main.blood#L97-L106) and [`Solver.propagate`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/blood/main.blood#L144-L185) | Store true and false as unsigned bytes 1 and 2, save the phase separately and widen arena offsets for vector indexing. |

The [heap key](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/rust/main.rs#L24-L27) packs the score above the complemented
32-bit variable ID, so smaller IDs win ties. During
[conflict analysis](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/cpp/main.cpp#L199-L234), a stamp limits each nonroot
variable to one bump per conflict. Slot 1 tracks the first literal seen at
the highest decision level below the current one, if there is such a literal.

[Restarts](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/blood/main.blood#L240-L274) backtrack to level zero every 128
conflicts. Every fourth restart, stable compaction keeps original records,
learned clauses of length at most three and the last 128 learned clauses.
The solver copies only displaced records, rebuilds watches in record order
and replays the root trail.

## Checks and evidence

The [timed batches](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/bench.py#L359-L366) contain 40 crafted SAT, 40 industrial
SAT and 20 UNSAT formulas. The extra `3col60_5_9` check is untimed.
The [oracle](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/cdcl-sat/bench.py#L522-L550) checks each fixed model against the original
clauses or validates a stored reverse unit propagation proof. Timed solvers
emit a model or `UNSAT`, never the proof. [Differential checks](verify.py)
also compare witnesses and exhaustively check small UNSAT instances.

The [paired-v4 report](../../../results/20261225-linux-x86_64-v3-paired-v4/report.md)
measures whole batches at `d89f5ced`. Matching answers do not establish equal
search traces, and those timings do not isolate the cost of watch handling.
