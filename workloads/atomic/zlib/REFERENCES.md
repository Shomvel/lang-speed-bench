# zlib — implementation references

The [frozen inflate contract](../../../SPEC/01-zlib.md) requires one gzip
member per file, stored, fixed and dynamic DEFLATE blocks, and an exact
size and CRC32 check before emitting the decoded bytes.

## Upstream examples

These releases provide comparison points for the inner loops. Similar
code does not establish where a particular port got its implementation.

| Source | What to compare | Boundary |
| --- | --- | --- |
| libdeflate v1.23 · [`REFILL_BITS_BRANCHLESS`](https://github.com/ebiggers/libdeflate/blob/78051988f96dc8d8916310d8b24021f01bd9e102/lib/deflate_decompress.c#L206-L254) | Load a little-endian word, then advance by the number of whole bytes that fit in the accumulator. | The fallback tracks virtual zero bytes with `overread_count`. Here a peek may see zeros, but consuming unavailable bits fails. |
| libdeflate v1.23 · [`build_decode_table`](https://github.com/ebiggers/libdeflate/blob/78051988f96dc8d8916310d8b24021f01bd9e102/lib/deflate_decompress.c#L936-L981) | Group long codes by prefix and point the main table at a subtable. | libdeflate tracks remaining code space to size a subtable. The ports take the longest suffix for each nine-bit prefix. |
| fdeflate v0.3.7 · [`fill_buffer`](https://github.com/image-rs/fdeflate/blob/c365c7e6ffa81feb2e1fb762eed7299f05c9b0ca/src/decompress.rs#L157-L172) | The word path advances by `(63 - have) / 8` bytes and sets the count with `have OR 56`. | fdeflate pads a temporary word at the tail. The ports add the remaining bytes individually. |
| fdeflate v0.3.7 · [`read_compressed`](https://github.com/image-rs/fdeflate/blob/c365c7e6ffa81feb2e1fb762eed7299f05c9b0ca/src/decompress.rs#L624-L660) | A match at distance one reduces to filling the destination with the previous byte. | fdeflate can defer output or copy wide chunks into spare capacity. Every local copy ends within the match. |
| Zig 0.14.1 · [`Inflate.dynamicBlock / decodeSymbol`](https://github.com/ziglang/zig/blob/d03a147ea0a590ca711b3db07106effc559b0fc6/lib/std/compress/flate/inflate.zig#L224-L258) | Peek enough bits for a long code, consume its actual width and pass a length and distance to the history writer. | Zig uses a [circular history buffer](https://github.com/ziglang/zig/blob/d03a147ea0a590ca711b3db07106effc559b0fc6/lib/std/compress/flate/inflate.zig#L44-L66). The ports keep the entire initialized `ISIZE` output and read history from it. |

## In this repository

Each compressed-block iteration refills once for a literal, an end code
or an entire match. A nine-bit lookup selects one of 512 primary entries.
A leaf gives the symbol and consumed width; a branch gives an offset and
width for the second lookup. The decoder reuses the code-length table
when another dynamic block follows.

After checking both ranges, the decoder copies a disjoint match in one
step or fills a distance-one run. For other overlaps, each step doubles
the available prefix. At distance 3 and length 11, the decoder copies 3,
then 6, then 2 bytes from the same starting position.

| Language | Source | Implementation choice |
| --- | --- | --- |
| C++ | [`Bits::refill`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/zlib/cpp/main.cpp#L31-L55), [`Huff::build`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/zlib/cpp/main.cpp#L79-L129), [`inflate_block`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/zlib/cpp/main.cpp#L203-L239) | Keep the primary array inside `Huff`, size the secondary vector by prefix and copy exact ranges with `std::copy_n` or `std::fill_n`. |
| Rust | [`inflate_gzip`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/zlib/rust/main.rs#L383-L400), [`inflate_block`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/zlib/rust/main.rs#L317-L373) | Initialize the output with `vec![0; n]`, then use slice `copy_within` and `fill` after checking the distance and remaining capacity. |
| Zig | [`Huff.decode`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/zlib/zig/main.zig#L135-L148), [`inflateBlock`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/zlib/zig/main.zig#L244-L281) | Truncate the primary index to `u9`. Each doubling step supplies disjoint slices to `@memcpy`; runs use `@memset`. |
| Blood | [`inflate_block`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/zlib/blood/main.blood#L181-L224), [`crc32`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/zlib/blood/main.blood#L226-L240) | Declare four local `u64` arrays for bases and extra widths, use `std.slice.copy_within` and `fill`, and generate the CRC table inside `crc32`. |

All four compute reflected CRC32 in a separate byte pass. Unlike Blood,
[`C++ CRC_TABLE`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/zlib/cpp/main.cpp#L163-L171), [`Rust CRC_TABLE`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/zlib/rust/main.rs#L239-L253) and
[`Zig crc_table`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/zlib/zig/main.zig#L181-L190) are compile-time constants.
The source alone cannot tell us whether the compiler folds Blood’s loop.

## Checks and evidence

The [inflate oracle](../../../harness/oracles/inflate.py) accounts for 42
checks: 16 files, two concatenated batches and 24 edge cases. It compares
the files with raw data and Python gzip, and checks the edge cases as
single members with Python zlib. [Stream tests](../../../tests/stream_edges.py)
also exercise repeated inputs and corrupted trailers.

Only the Silesia and synthetic batches are timed. The [paired release
diagnostic](../../../results/diagnostics/paired-v2/README.md#memory-and-initialization)
reports minor faults and peak memory for Rust and Blood on Silesia.
It does not isolate refill, match copying or CRC table construction.
