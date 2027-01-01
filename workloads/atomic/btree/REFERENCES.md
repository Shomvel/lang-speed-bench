# btree — implementation references

The [B+ tree contract](../../../SPEC/04-btree.md) fixes 32 slots per
page, one exact minimum per child, 16:16 splits before descent, linked
leaves and the same ordered operations for both key widths.

## Upstream examples

These are comparisons of data structures and operations. The links pin
specific releases; they do not establish that the benchmark was derived
from either library.

| Source | What to compare | Boundary |
|---|---|---|
| [Abseil 20260817.0 · `btree_node::LeafLayout` and `InternalLayout`](https://github.com/abseil/abseil-cpp/blob/2065f4ded0558c6f89fee67c8e5228feb4eb960e/absl/container/internal/btree.h#L608-L643) | Keep child storage out of leaves and size each node type separately. | Abseil derives capacity from a byte target and reserves an extra child slot internally. Here a branch has 32 minima paired with 32 child IDs. |
| [Abseil · `lower_bound` and `upper_bound`](https://github.com/abseil/abseil-cpp/blob/2065f4ded0558c6f89fee67c8e5228feb4eb960e/absl/container/internal/btree.h#L775-L788) | A different comparison predicate changes which side of an equal key the search returns. | Abseil can select a linear scan. Both local searches use binary search. |
| [TLX 0.6.1 · `LeafNode`](https://github.com/tlx/tlx/blob/b6af589954fafd334f2f373b057a8886e1c6abc8/tlx/container/btree.hpp#L271-L290) | Keep adjacent leaves linked so a range scan can continue without another descent. | TLX stores key/value pairs and links both ways. Here separate key and value arrays share one forward link per leaf. |
| [TLX · `BTree::split_leaf_node`](https://github.com/tlx/tlx/blob/b6af589954fafd334f2f373b057a8886e1c6abc8/tlx/container/btree.hpp#L2074-L2104) | Copy the upper half to a new sibling and reconnect the leaf chain. | TLX returns the largest remaining left key. The local parent records the new right minimum alongside the left minimum. |

## In this repository

A branch search finds the last minimum at or below the probe, falling
back to child zero. A leaf search finds the first key at or above it.
For example, a probe equal to the first key of a new right leaf must
select that child and then land on its slot zero.

| Language | Source | Implementation choice |
|---|---|---|
| C++ | [`Key16` and `Tree`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/btree/cpp/main.cpp#L18-L57), [`btree_put`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/btree/cpp/main.cpp#L223-L246) | Compares the high word first and uses the low word on ties. The templated tree aligns branch pages to 64 bytes and updates the first minimum before splitting a full child. |
| Rust | [`Key for u128`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/btree/rust/main.rs#L17-L25), [`BranchPage::find`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/btree/rust/main.rs#L70-L84), [`Tree::split_leaf`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/btree/rust/main.rs#L212-L222) | Packs the two words into a `u128`. Search clamps the slice to page capacity. A split borrows disjoint pages with `get_disjoint_mut` and copies the upper slices. |
| Zig | [`Tree` and `init`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/btree/zig/main.zig#L10-L49), [`allocateLeaf` and `allocateBranch`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/btree/zig/main.zig#L73-L108) | Specializes the tree by `comptime` key type. The arenas reserve space up front, reuse free IDs and call `addOneAssumeCapacity` for fresh pages without filling every slot. |
| Blood | [`Key16`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/btree/blood/main.blood#L25-L41), [`Tree.split_leaf` and `split_branch`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/btree/blood/main.blood#L259-L286), [`Tree.rebalance_leaf`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/btree/blood/main.blood#L352-L388) | Compares two words. Explicit loops move 16 entries on a split and only the occupied right slots on a merge. |

A split always moves half a page, but a merge can move 15 or 16 entries. The
C++ and Blood source comparisons alone do not tell us whether the
compiler emits a conditional branch.

## Checks and evidence

The [generator](bench.py) selects `ycsb4m.bin` with 4,000,000 initial
keys for timing. The 10,000,000-key limit is a parser bound.
The 8,192-key `collapse.bin` exercises deletion and
rebuilding outside the timed set.

The [direct-address oracle](bench.py) computes seven 64-bit folds without
using a tree. [Additional checks](verify.py) cover split boundaries,
random operation sequences and malformed files. The [paired-v2 event
traces](../../../results/diagnostics/paired-v2/traces/README.md) compared
18 small inputs across both widths and five builds. They record structural
agreement for that revision, not timings for the page layouts above.
