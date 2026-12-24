# Where the extra C++ BFS page faults occur

The revised C++ traversal still incurred about **3,050 minor faults per
additional pass** on R-MAT with glibc 2.39. The faults occurred while
building the per-level result queue. They did not coincide with clearing
the per-root marks or bitmap. The [BFS contract](../../../../SPEC/05-bfs.md)
gives each lane a fresh 256-entry queue that grows as needed. The measured
ports use their standard containers and the system allocator, without
changing the queue size or tuning allocator thresholds for this graph.

## Release measurements

[release.csv](release.csv) covers 84 commands in an offline Linux guest:
seven release builds, four rounds and three modes. All matched the FIFO
oracle. Within each round take (1tx8 − 1t) / 7, then take the median.
The C++ estimate was 3,050.1 faults at [v1](https://github.com/Shomvel/lang-speed-bench/tree/e4a77dbfbab0a2c6fed03d8b00a4c2a6f1bd8525)
and 3,049.7 at [v2](https://github.com/Shomvel/lang-speed-bench/tree/2e12c630612647814259f7d31ea9758958f1dd55).
Other v2 estimates ranged from −0.1 to 13.4. Differences of separate
processes can be slightly negative. At v2 the C++ medians for 1t and
1tx8 were 71,949 and 93,297 minor faults, but the median peak RSS increased
only 58 KiB. None of these 84 commands had a major fault.

## Phase observations

In a separate offline guest, relink the v2 C++ application with just
the BFS translation unit instrumented. The unmodified control has the
same executable SHA-256 as the release check. Both binaries returned
the expected bytes for every invocation. Each observer pre-touched a
fixed 256 KiB array before traversal and emitted the records afterwards.

| Mode | Control faults | Instrumented process faults | Within traversal only |
|---|---:|---:|---:|
| 1t | 72,057; 72,057 | 72,125; 72,120 | 8,416; 8,416 |
| 1tx8 | 93,405; 93,406 | 93,474; 93,477 | 29,764; 29,764 |

Each 1tx8 trace records **21,348** minor faults in passes 2–8. Across
the two traces, all 42,696 fall between `step` and `found`, the call to
`bfs_step(0)`. The first pass also touches new storage elsewhere.
Median faults per later pass by root ID: 1 → 0, 2 → 724, 3 → 1,443,
5 → 883.

The third expansion for roots 2 and 3 discovers 543,379 and 546,721
vertices respectively. Both vectors grow to 1,048,576 slots. Immediately
after the merge, destroying the batch coincides with a reduction of
8,384,512–8,388,608 bytes in both the program break and the glibc arena.
This happens 28 times in those 14 passes. Later steps grow the heap and
touch pages again. The mapped-block total does not change. These are
phase boundaries; they do not identify individual allocator calls or
explain other languages' virtual memory behavior.

## Replay

Run `python3 -B results/diagnostics/paired-v2/bfs/check.py` from the repo
root. It checks the [record digests](collection.json), rebuilds the
binary event streams from [events.csv](events.csv), and prints the
per-pass and per-stage totals. Neither experiment contributes scores.

To collect a new trace, use a temporary export of v2 and apply
[observer.patch](observer.patch) from its root. Compile the changed
`main.cpp` with the v2 C++ flags, then relink the full application.
Run `taskset -c 2 BIN bfs MODE rmat20.csr` with MODE set to `1t` or
`1tx8`. Keep the normal output separate from the binary data on stderr.
Each record is 16 little-endian signed 64-bit values. The receipt lists
field names and stage IDs. Pass and root indexes are zero-based; root
indexes refer to IDs 1, 2, 3 and 5. The destructor marker records the
upcoming layer, one higher than the merge it immediately follows.
Program breaks are relative to the pre-traversal value. The first
control had a major fault; all instrumented traversal intervals had zero.
