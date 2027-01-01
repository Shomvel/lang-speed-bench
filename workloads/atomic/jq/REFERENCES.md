# jq — implementation references

The [frozen JSON contract](../../../SPEC/02-jq.md) specifies four filters
(`name`, `select`, `compact`, `entries`) over a sequence of JSON texts,
with one parse per input and one line per result.

## Upstream examples

These are source comparisons for scanning and escaping. Similar loops do
not establish the history of the ports or imply support for general jq.

| Source | What to compare | Boundary |
| --- | --- | --- |
| serde_json v1.0.140 · [`format_escaped_str_contents`](https://github.com/serde-rs/json/blob/762783414e6c4f8d670c9d87eb04913efb80d3be/src/ser.rs#L2091-L2125) | Index [`ESCAPE`](https://github.com/serde-rs/json/blob/762783414e6c4f8d670c9d87eb04913efb80d3be/src/ser.rs#L2137-L2157) by byte and emit the unchanged fragment before each escape. | The table leaves DEL untouched. The benchmark must write the six bytes `\u007f` in a quoted string. |
| yyjson 0.11.1 · [`char_is_type / char_is_ascii_stop`](https://github.com/ibireme/yyjson/blob/9e24d6bcead647231f81173cc5c6bb6c097c00e4/src/yyjson.c#L3633-L3662) | Use byte flags to find whitespace and the end of a plain ASCII run. | yyjson’s [`skip_ascii`](https://github.com/ibireme/yyjson/blob/9e24d6bcead647231f81173cc5c6bb6c097c00e4/src/yyjson.c#L5449-L5501) writes a terminator into the input. The ports keep the input immutable and store offsets. |
| Zig 0.14.1 · [`encodeJsonStringChars`](https://github.com/ziglang/zig/blob/d03a147ea0a590ca711b3db07106effc559b0fc6/lib/std/json/stringify.zig#L727-L766) | Keep a write cursor, flush the plain span at an escape, then emit the final span. | Zig switches on the byte and offers `escape_unicode`. The ports consult a table and keep validated non-ASCII UTF-8 bytes intact. |

## In this repository

The parser tracks up to 512 open containers on an index stack. Each
four-word token holds a kind, offset, length and exclusive next index.
Field lookup checks decoded key lengths before comparing bytes, then
uses the next index to skip a nonmatching field’s entire value. Plain
strings and numbers point into the input, preserving number spelling.
Only escaped strings need space in the decoded-string arena.

Start with 4,096 tokens and a 4 KiB arena. When a single value reaches
token 4,097, request `ceil(input_bytes / 4)` total slots, clamped to
8,192–1,048,576. The tape can grow further and retains capacity across
values. Output starts with one eighth of the input size for `name` and
`select`, and the full input size for `compact` and `entries`.

| Language | Source | Implementation choice |
| --- | --- | --- |
| C++ | [`append / push`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/cpp/main.cpp#L59-L92), [`run_mode`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/cpp/main.cpp#L470-L515) | Append spans with vector `insert` without resizing first. Mark the reservation branch `[[unlikely]]` and dispatch once to a mode template. |
| Rust | [`reserve_document`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/rust/main.rs#L102-L119), [`quote`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/rust/main.rs#L395-L425), [`run_loop`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/rust/main.rs#L516-L565) | Keep `reserve_exact` in a cold helper, append spans with `extend_from_slice` and pass a concrete query function to the generic loop. |
| Zig | [`push`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/zig/main.zig#L62-L74), [`quote`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/zig/main.zig#L300-L317), [`runMode`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/zig/main.zig#L382-L422) | Mark precise tape reservation unlikely, append plain slices between escapes and specialize the loop with `comptime mode`. |
| Blood | [`Parser.init_luts`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/blood/main.blood#L21-L41), [`Parser.field / quote`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/blood/main.blood#L281-L315), [`run`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/blood/main.blood#L386-L443) | Initialize whitespace, string and escape tables once per parser, then choose one of four explicit loops. |

[`C++`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/cpp/main.cpp#L20-L52), [`Rust`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/rust/main.rs#L25-L69) and
[`Zig`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/jq/zig/main.zig#L9-L41) define all three tables as compile-time constants.
In each escape table, zero means copy the byte unchanged, one selects
the six-byte Unicode escape and any other entry supplies a short escape.

## Checks and evidence

The [query oracle](../../../harness/oracles/queries.py) defines 32 checks.
For sharded input, concatenate results in file order and compare with
jq on the unsplit file. A known result covers depth 512 independently.
[Stream tests](../../../tests/stream_edges.py) also cover malformed
suffixes, invalid UTF-8 and tape growth.

Timing covers `access` with `name` and `compact` at one and four processes,
plus a compact batch of three NativeJSON documents and the entries file.
The `select` and `from_entries` filters are correctness checks only.

The [paired release diagnostic](../../../results/diagnostics/paired-v2/README.md#memory-and-initialization)
records fewer minor faults for Zig Safe on `access/name/1t` after the
output hint shrank, with little change for Zig Fast. The comparison
includes other edits and cannot isolate the cost of the hint.
