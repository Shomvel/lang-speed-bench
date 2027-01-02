# 01 · DEFLATE inflate

[Implementation references](../workloads/atomic/zlib/REFERENCES.md)

Invocation: `EXE zlib inflate FILE.gz [FILE.gz ...]`. Concatenate the original
file contents on stdout. Input is a single gzip member per file with a 10-byte
header (CM=8, FLG=0) and an 8-byte little-endian CRC32/ISIZE trailer. Accept
the RFC 1951 stored, fixed and dynamic blocks used by gzip, including block
boundaries away from byte boundaries. No compression timing.

- Consume least-significant bit first using a 64-bit bit buffer. A speculative
  table peek may zero-pad at EOF; consuming unavailable bits is an error,
  even when those zeroes would complete an end-of-block code. Validate each
  literal or match before writing it. For stored blocks, byte-align and
  validate LEN, NLEN and both ranges before copying the payload directly.
- Generate canonical Huffman codes from lengths and reverse each code. Use
  512 primary slots and allocate a contiguous secondary table per longer
  prefix using the maximum suffix length for that prefix. A 32-bit leaf stores
  symbol and consumed bit count; a branch stores base and suffix width. Check
  oversubscription, lengths, repeats and end-of-block. Accept a single-bit
  singleton distance code and a never-used empty distance alphabet.
- Allocate and initialize one ISIZE output (limit 64 MiB/file) for each
  member, without sharing a scratch buffer across files. The allocator
  and OS may still reuse pages. Use the preceding up to
  32 KiB of this output as history. Copy matches forward, including overlap,
  with no speculative overwrite. Compute reflected CRC32 (0xedb88320) in a
  separate byte pass using a 256-entry table. Reject wrong sizes, checksums,
  extra compressed bytes, truncated reads and reserved codes.
- Time two batches: 12 Silesia inputs and four synthetic files (source code,
  JSON lines, deterministic high entropy and long runs). Generate once with
  GNU gzip 1.12 -n -6, check compressed and decompressed hashes. Verify each
  file and each batch outside timing against Python gzip and the locked raw
  data. Time process launch, reads, allocation, inflate, CRC and stdout to
  /dev/null. The harness never passes an option to skip output work.

The [untimed fixtures](../harness/oracles/inflate.py) include a maximum
length match at distance one, history crossing an unaligned block boundary,
a transition to stored data, empty and singleton distance alphabets, and
malformed inputs. Python's zlib checks each fixture as one complete gzip
member with no trailing bytes. A rejected input must produce no output.
