# Did key specialization change the tree operations?

On 18 small inputs, **all ten combinations of build and key width
produced identical event streams** for each input, including page
splits, borrowing, merges and scans. The uninstrumented part of each
output (seven 64-bit folds) also matched the independent direct-address
oracle. This checks the change to typed pages and, in Rust, the use of
`partition_point`. It does not count comparisons inside each binary
search or establish performance on the ten-million-key workload.

We instrumented temporary copies of the [four implementations at 43316d3](https://github.com/Shomvel/lang-speed-bench/tree/43316d3d789d64cadabe8f345751bb1e6c438ffc/workloads/atomic/btree).
This was an untimed correctness check on macOS arm64 with Clang 21.1.8,
Rust 1.94.1, Zig 0.14.1 (both safety modes) and Blood 0.0.21, separate
from every Linux measurement. All 180 invocations exited 0 with empty
stderr. The [event counts and SHA-256 digests](btree-structure.csv)
record one common stream per input, not ten copies.

## What was checked

Use the 8,192-key `collapse.bin` from [bench.py](../../../workloads/atomic/btree/bench.py)
and all 17 valid traces from [verify.py](../../../workloads/atomic/btree/verify.py).
The latter include page-size boundaries, emptying and rebuilding trees,
and randomized insert, delete, read and scan interleavings. The maximum
initial population here was 12,000. Compare between builds and between
widths, and independently reconstruct operations, updates and scan values
using the ranks in the input. Check free-list order, live page IDs, one
leaf lookup per search and one branch lookup per level.

| Event | 8,192-key trace | All inputs |
|---|---:|---:|
| Branch lookups | 75,755 | 349,734 |
| Leaf lookups | 39,915 | 193,289 |
| Splits | 1,053 | 3,605 |
| Borrow from left / right | 1,231 / 57 | 3,968 / 220 |
| Merges | 387 | 1,283 |
| Free-list reuses | 128 | 463 |
| Values folded by scans | 23,015 | 2,279,206 |
| All 20 event types | 207,929 | 3,305,855 |

## Event digest format

The event hash excludes the ordinary 56-byte response. Each event appends
two little-endian u64 words: the tag (1–20 in CSV column order starting
with `reset`) and its payload. Read events in execution order.

- `reset`, `erase`, `get`: zero. `cursor`, `reuse`, `recycle`: the page
  ID. `grow` and `shrink`: the new height.
- `split`, `borrow_right`, `borrow_left`, `merge`: left ID × 65,536 +
  right ID. Record the split after allocating the new page.
- `put` and `update`: the incoming value. An existing-key PUT records
  both events. `op`: the raw operation word before dispatch.
- `scan`: requested limit. `scan_page`: page ID × 65,536 + starting slot.
  `scan_fold`: each value before folding.
- `leaf_find` and `branch_find`: occupied slots × 64 + result index.

The 16-bit page fields are specific to the small traces. These events
do not encode a full page image, the probes used to locate each slot,
or compiler-generated instructions.
