# 04 · In-memory B+ tree

[Implementation references](../workloads/atomic/btree/REFERENCES.md)

Each timed case runs the entire trace in a new process on one CPU, once
with 8-byte unsigned keys (`u64`) and once with 16-byte composite keys
(`key16`). All tree operations, including loading, are measured. This is a
[YCSB-style](https://github.com/brianfrankcooper/YCSB/wiki/Core-Workloads)
operation mix, not the Java benchmark client or an end-to-end database score.

## Inputs

[bench.py](../workloads/atomic/btree/bench.py) uses PCG XSL RR 128/64 with
seed `0xB7EE2076`, stream 54. The 128-bit recurrence uses multiplier
47026247687942121848144207491837523525 and increment 109. Advance from
zero, add the seed, advance once, then advance before each output. Rotate
the XOR of the new state's halves right by its high six bits. Sample a rank
below n by discarding draws below 2⁶⁴ mod n before taking the remainder.
The scrambled Zipf CDF uses exact integer weights floor(2⁴⁸/i) for ranks
i = 1…n and maps them through the Fisher–Yates permutation. No floating
point or external PRNG package is needed.

File layout: ASCII `BT32`, then little-endian u32 counts n, C, A, E, mixed;
n permuted ranks followed by C+A+E+mixed little-endian u32 operations.
The upper nibble identifies GET=0, PUT=1, SCAN=2 or ERASE=3. The remaining
28 bits are the rank. Reject a zero or over-10M initial population, E above
1M, wrong length, duplicate/out-of-domain build ranks, out-of-domain
operations (rank ≥ n+E) or unknown codes. The paired-v4 trace
`ycsb4m.bin` is 24,880,024 bytes. Its SHA-256 is pinned in the generator.

1. Build 4,000,000 keys in order with value rank + 1. Scan all leaves to
   checksum, reset the same arena, then build the full random permutation
   and checksum again.
2. C: 400,000 Zipf point reads.
3. A: 400,000 Zipf operations, 50% reads and 50% updates. Draw the order
   of each pair, then draw the two ranks independently.
4. E: 20,000 operations, 95% 100-key forward scans and 5% inserts. One
   uniformly located insertion per 20 operations. Inserts extend the
   domain at the right edge; scans begin at the first key ≥ the requested
   rank and stop after 100 values or at end of tree.
5. Mixed: delete the first 400,000 randomized keys, probing each removed
   key after deletion, reinserting every second key, and making one uniform
   point probe per deletion. Checksum the final ordered contents.

## Structure and operations

Take s = rank × 0x9e3779b1. The 8-byte key is the rank in the high 32 bits
and the low 32 bits of s. The 16-byte key is the unsigned lexicographic pair
(rank >> 8, (rank mod 256) × 2⁵⁶ + s mod 2⁵⁶). Thus 256 consecutive keys
share the first word. Both representations preserve rank order; store and
compare **both** words for the latter, never substitute a rank or hash.

Use a B+ tree with **32 slots per page**. Leaves store values and a right
sibling link; branches store children and their exact subtree minima.
Reuse retired pages and the allocation across the two builds. Representation
is a language choice: typed pages, compile-time key specialization, checked
page slices and standard overlapping range moves are all permitted. There
is no runtime key-width requirement. The implementations reserve
floor((n+E)/15)+18 pages and initialize pages as needed. Non-root pages
hold at least 16 entries; the geometric sum n/16+n/16²+… plus the root
and rounding gives the bound (using n+E as the maximum population).

Descend using binary search (rightmost minimum ≤ key, clamped to the first
child; lower bound at a leaf). Split a full page 16:16 **before** descending
into it, including for updates. Store both child minima. Insert and erase
by shifting the affected suffix by one slot. Delete bottom-up with a stack of
eight ancestor positions. At 15 entries, prefer the left sibling, or the
right when leftmost. Borrow one if the sibling holds more than 16;
otherwise merge right into left and recycle the right page. Repair minima
all the way up as necessary and collapse a one-child root. At most 11M
distinct keys fit safely within the eight-level stack. Do not bulk-load,
use library maps, cache cursor paths, or special-case sorted input.

## Output and oracle

The word fold starts at 0xcbf29ce484222325 and updates by
`(state XOR word) × 0x100000001b3` mod 2⁶⁴. Each PUT stores
`((index+1) << 32) | (rank+1)`, with zero-based index counting from the
first permutation word. GET, PUT and ERASE return the previous value or zero.
A SCAN returns a fresh fold over its ordered values. Emit seven little-endian
u64s: two ordered build folds, one fold of the replies in each of C/A/E/mixed,
and the final ordered fold.

The independent Python oracle uses direct addressing and linear scans over
ranks, without a tree. Both widths produce 56 bytes, full-output SHA-256
`403660bc2747b5df5feea763e617ebbee2ea9982a640329984d098020b256fee`.
The untimed 8,192-key trace deletes every key and rebuilds one third of
the tree. Run `python3 workloads/atomic/btree/verify.py BIN ...` for extra
split boundaries, random interleavings of deletion, update and scans, and
malformed-input checks.
The [untimed v2 comparison](../results/diagnostics/paired-v2/traces/)
records lookup slots, splits, borrowing, merges, page reuse and scan values
across the five builds and both widths. The 18 event digests match the
[v1 traces](../results/diagnostics/implementation/btree-structure.md).
