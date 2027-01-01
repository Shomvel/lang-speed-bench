# 07 · CDCL SAT

[Implementation references](../workloads/atomic/cdcl-sat/REFERENCES.md)

Run `cdcl-sat solve FILE [FILE ...]` on one core. Time input decoding, clause
construction, search and model serialization. No external solver, preprocessing,
problem-specific simplification, randomness or time-based stopping condition.

## Workload

The timed suite uses 100 SAT Competition formulas distributed by the
[Global Benchmark Database](https://benchmark-database.de/): 40 crafted
SAT instances (`crafted-40`), 40 industrial SAT instances (`industrial-40`)
and 20 UNSAT instances (`unsat-20`). Solve each file independently and
concatenate answers in batch order. An extra UNSAT instance,
`3col60_5_9.cnf`, is checked outside timing.

The [fixture manifest and oracle](../workloads/atomic/cdcl-sat/bench.py)
pin the SHA-256 of each decompressed DIMACS file. `prepare` can use a directory
prepopulated with those exact files. Downloads occur only during setup.

Historical single-file cases from the graph-coloring suite:

| File | Competition tracks | Variables | Clauses | Expected |
|---|---|---:|---:|---|
| [3col120_5_2.cnf](https://benchmark-database.de/file/037c423f56548082b1935e88c48ffdda) | handmade 2002, anniversary 2022, main 2023 | 240 | 1,026 | SAT |
| [3col160_5_6.cnf](https://benchmark-database.de/file/055836a43eb318de92f09c555ba4f3b5) | handmade 2002, anniversary 2022 | 320 | 1,366 | SAT |
| [3col60_5_9.cnf](https://benchmark-database.de/file/010c9d7a6e9e6cac63f110915d9dd56e) | handmade 2002, anniversary 2022 | 120 | 516 | UNSAT |

The benchmark subset uses ASCII `p cnf N M`, 1 ≤ N ≤ 1,000,000, 0 ≤ M ≤
1,000,000, then M clauses terminated by zero. Variables are numbered 1…N.
Each appears at most once per clause. Whitespace between tokens is limited
to space, horizontal tab, CR and LF. Allow comments starting with `c`,
empty clauses, unit clauses and an empty formula. Reject out-of-range,
duplicate or missing literals, a missing terminator, and extra clauses.

## Frozen algorithm

* Encode a literal as `2 * (id - 1) + negative`. Store all clauses in one
  growable u32 arena, with offset 0 reserved. Each record contains length,
  two next links and its literals. Watch the first two literals via intrusive
  LIFO lists (link = twice the offset plus slot). Root units go on the trail.
* Propagate FIFO. On a false watch, keep a satisfied other watch. Otherwise
  swap in the first nonfalse remaining literal, splicing at the new list
  head. If none exists, enqueue the other watch or report a conflict.
* Integer VSIDS max-heap: all variables start at zero, smaller ID wins ties.
  Remove assigned variables lazily, reinserting missing ones on backtrack.
  Decide positive first, then reuse the last assigned phase. Bump each
  nonroot variable seen during resolution by 65,536 once per conflict.
  Every 32 conflicts shift scores right by one and heapify bottom-up.
* Resolve backwards along reasons until only the first UIP remains at the
  current level. The negated UIP leads the new clause; swap the first
  encountered literal at each new maximum lower level into slot 1. Jump to
  that level (or zero), then assert the learned clause.
* Every 128 conflicts restart at level zero. Every 512, stably compact the
  arena: retain original clauses, learned clauses of length ≤3 and the last
  128 learned clauses. Rebuild watches in record order and rescan the root
  trail. Stale root reasons are never followed by conflict analysis.

## Independent check

A solution is `SAT\n`, exactly N ASCII bits in variable order (1 = true)
and a newline. The frozen witness fixes tie-breaking and is checked against
**every original clause**. For `UNSAT\n`, the Python checker validates a
stored reverse unit propagation (RUP) certificate from the
[20-proof archive](../workloads/atomic/cdcl-sat/unsat_proofs.tar.xz)
or the [788-step proof for the untimed case](../workloads/atomic/cdcl-sat/3col60_5_9.rup).
The timed solvers do not emit proofs. The checker negates
each proposed lemma and requires a contradiction by unit propagation using
only earlier clauses. No solver or oracle runs inside another implementation.

For additional differential checks, run
`python3 workloads/atomic/cdcl-sat/verify.py BIN ...`. This checks 500 fixed-seed
formulas with at most ten variables against model evaluation or exhaustive
enumeration, and thirteen malformed inputs.
