# http — implementation references

The [HTTP contract](../../../SPEC/03-http.md) fixes a bodyless HTTP/1.1 GET
server on loopback: one level-triggered epoll loop per worker, 128 slots,
8 KiB of input and 4 KiB of inline output per slot, and at most 16 responses
per batch.

## Upstream examples

These releases illustrate individual decisions in the request and write
paths. Similar code does not establish which implementation came first or
which sources the authors consulted.

| Source | What to compare | Boundary |
|---|---|---|
| [httparse 1.10.1 · `URI_MAP`, `TOKEN_MAP`, `HEADER_VALUE_MAP`](https://github.com/seanmonstar/httparse/blob/9f29e79f9832dbd0ae5220acb17c1866745bdecd/src/lib.rs#L69-L98) | Index a 256-entry table by byte to check membership in a character class. | The servers combine three flags in one byte. Their targets exclude `#` and bytes above ASCII, both accepted by `URI_MAP`. |
| [picohttpparser 1.5 · `is_complete`](https://github.com/h2o/picohttpparser/blob/54413dc68acd3aca70317d3c0a8c1d45819c9de2/picohttpparser.c#L205-L231) | Resume the terminator scan up to three bytes before the previous end so a delimiter can straddle reads. | The local scanners resume at the last buffered byte and look back from LF. They reject bare LF. |
| [nginx 1.28.0 · `ngx_http_parse_request_line`, `sw_method`](https://github.com/nginx/nginx/blob/481d28cb4e04c8096b9b6134856891dc52ecc68f/src/http/ngx_http_parse.c#L157-L193) | Switch on token length before testing literal bytes. | nginx distinguishes methods. The benchmark accepts only GET and uses length to narrow header names. |
| [uWebSockets 20.51.0 · `AsyncSocket::write`](https://github.com/uNetworking/uWebSockets/blob/53e835c1fa71ea64303b48418fec46533318bf91/src/AsyncSocket.h#L238-L274) | Drain pending bytes before sending new data; retain the unsent suffix after a short write. | This path can append data to a socket buffer. Here a blocked writer keeps an offset in its fixed array and stops reading. |

## In this repository

All four servers frame a header before parsing it. They check CR and LF
only for bytes at or below CR, then scan the target and fields using the
class flags. Lengths 4, 10, 14 and 17 select candidates for `Host`,
`Connection`, `Content-Length` and `Transfer-Encoding`; each name still
needs an ASCII case-insensitive match.

| Language | Source | Implementation choice |
|---|---|---|
| C++ | [`header_len`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/http/cpp/main.cpp#L71-L90), [`Client::response`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/http/cpp/main.cpp#L180-L242) | Marks the CR/LF path `[[unlikely]]`. The constructor leaves idle arrays uninitialized. A pointer starts at `output.data() + queued` and advances as bytes are written. |
| Rust | [`parse_request`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/http/rust/main.rs#L131-L167), [`Client::response`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/http/rust/main.rs#L212-L272) | Matches the target directly against byte strings. Slots start zeroed; each response borrows a 256-byte array from the unused output suffix. |
| Zig | [`parse_request` and `Out.quote`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/http/zig/main.zig#L136-L168), [`Client.response`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/http/zig/main.zig#L170-L215) | Switches on path length, then compares exact paths. The arrays start `undefined`; `Out` points into a 256-byte window and quotes `comptime` strings. |
| Blood | [`serve`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/http/blood/main.blood#L359-L380), [`response` and `batch`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/http/blood/main.blood#L207-L255) | Calls `init_char_class()` once at server setup. Each peer keeps a `Bytes` input, consumes one prefix per batch and writes into a slice of the inline output. |

A 256-byte budget per response lets 16 replies fit without growing the
output array. The writers append only the bytes produced. In the JSON
case each writer emits punctuation and quotes the two fixed strings for
each request. A compiler may fold literal work; the sources do not cache
a serialized response.

## Checks and evidence

The [wire oracle](../../../harness/oracles/http.py) checks one and four
workers, including fragmented requests, the 8 KiB boundary, malformed
headers, a request split across batches and a slow reader. Only plaintext
and JSON enter the timed set; health remains a protocol check.

The [client calibration](../../../results/diagnostics/http/README.md)
varied connection count, burst depth and client threads. The selected
throughput burst contains 32 requests; the separate latency probe uses
16. Those experiments do not isolate the cost of the byte table, route
dispatch or output cursor.
