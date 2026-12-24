# BFS worker lifetime

Every parallel command created its helpers once. None created a replacement,
even with 51,216 nonempty levels in the repeated path test or 512 root visits
in the repeated star test. **Four logical lanes did not always mean four OS
threads.** All parallel runs used CPUs 0–3.

| Release builds | Mode | Commands | Helpers created per command | Peak tasks including caller |
|---|---|---:|---:|---:|
| All five | 1t | 15 | 0 | 1 |
| C++, Rust, Zig Fast and Safe | 4t or 4tx8 | 24 | 3 | 4 |
| Blood | 4t or 4tx8 | 6 | 4 | 5 |

On R-MAT the first helper created by Blood accounted for **0.107%** (4t)
and **0.206%** (4tx8) of the scheduler CPU increments between complete
snapshots. The other three each accounted for 19.75–25.62%. In five of
the six Blood parallel commands all five tasks accrued CPU within at least
one common sampling interval. This can include time sharing: it does not
show five tasks executing simultaneously. The remaining command (star 4t)
had only two complete snapshots. Zero observed progress there for the
caller and first helper does not establish inactivity.

**Source interpretation, separate from the event trace.** In the Blood
v0.0.21 release source, the runtime [starts the rescue thread before its
first worker](https://github.com/anomalyco/blood/blob/37743b769c9addf5c6ed0357caede6d6e8979992/std/rt/sync.blood#L4816-L4877).
The [rescue routine](https://github.com/anomalyco/blood/blob/37743b769c9addf5c6ed0357caede6d6e8979992/std/rt/sync.blood#L3997-L4001)
is not a task carrier; it monitors the pool and wakes or starts workers.
That order and the low CPU share are consistent with the first helper
being the rescue thread, not a fifth traversal lane. The event recording
does not contain call stacks and cannot assign this role on its own.

## Evidence and limits

One offline Linux guest, 8 vCPUs and 16 GiB. Unmodified BFS-only release
builds at `43316d3d789d64cadabe8f345751bb1e6c438ffc` passed seven official
gates each. The 45 diagnostic commands also exited successfully and matched
the independent FIFO histograms byte for byte. The guest was removed.
No timing or score comes from this diagnostic.

The native command used `taskset -c MASK env BLOOD_THREADS=N BINARY bfs MODE FILE`
with CPU 2 and N=1 or CPUs 0–3 and N=4. A launcher reported its own PID
then executed this command. Linux perf 6.8.12 recorded task events for
that command only (`perf record -q -B -N -e dummy:u -o TRACE -- CHILD`).
A positive control created two consecutive groups of three helpers:
all six native IDs matched their creation and exit records, peak three.
The BFS traces contained 96 helper creations and 96 exits with no reported
loss. The observer checked the executable's own tasks, identity, CPU masks
and scheduler counters in 9,605 scans with a 1 ms sleep between scans.
All 45 commands had a complete scan; none had an observed mask mismatch.
Snapshots are sequential and may miss brief transitions. Neither record
identifies logical lane assignments or individual root boundaries.

Inputs: the locked R-MAT graph; a path 0–1023 plus isolated 1024 with roots
0, 1023, 512, 0, 1024, 256, 1023, 0; and a star centered at 0 with leaves
1–2048 plus isolated 2049, roots (0, 2049, 1, 2048) repeated 16 times.

## Reading the data

[workers.csv](workers.csv) has one row per command. [verification.json](verification.json)
binds it to the control, commands, inputs, outputs and digests.
Run `python3 -B check_csv.py` here to check event order and counts,
rebuild the two small graphs and their histograms from graph distances,
and check the R-MAT stream against the published digest. This verifies
the table, not the origin of the kernel records.

- `lanes` is the requested width. `root_visits` and `levels` include all passes.
  `output_bytes` and `output_sha256` cover the entire ordered output.
- `trace` lists helper creation (C) and exit (E) in event order, renumbered
  from 1 by creation. Counts and `peak_helpers` exclude the caller.
- `scans` counts nonempty snapshots; `sampled_peak` includes the caller.
  `full_scans` counts snapshots with the caller and all recorded helpers.
  `mask_mismatch` is 1 if any observed mask differed from the request.
- `team_sched_ns` gives scheduler runtime increments between the first
  and last complete scans, caller first, then helpers in creation order.
  `team_advances` counts adjacent complete scan intervals with a positive
  increment for each task. Both fields are blank without two complete scans.
  `peak_advancing` is the largest number of tasks with a positive increment
  in the same interval, or 0 without such an interval.
