# 03 · HTTP/1.1 over loopback

For [runtime-v1](runtimes.md), the capacity limits below describe
application buffers. A selector or a TCP stream may mediate epoll and
buffer additional bytes internally. The server load check in that matrix
uses the throughput window, with lifetime CPU also recorded.

Start one process per worker with `http serve PORT`. Bind 127.0.0.1 with
SO_REUSEADDR and SO_REUSEPORT and backlog 128; no other interfaces. One level
triggered epoll loop per process. Each has 128 connection slots, each with
8 KiB of input storage and a fixed **inline 4 KiB output array**. Keep the
slot for the worker lifetime; reset lengths, offsets and flags on reuse.
Read up to the remaining capacity, parse complete headers and generate up
to 16 responses per batch. Each response is under 256 bytes. Process buffered
work before waiting for more input. Preserve partial headers. After a short
write, advance the sent offset and keep sending until the batch drains or
the socket would block. Only then switch to writable-only interest while
there are unsent bytes; never read over backpressure.
Enable TCP_NODELAY on peers where supported. No HTTP library.

The measured protocol is a strict, bodyless HTTP/1.1 subset. First locate the
header terminator and check CRLF framing incrementally. Then scan the request
line and fields in one forward pass, validating target, name and value bytes
while finding delimiters. Use slices of the receive buffer for comparisons,
trimming and field-specific checks. Route by exact path.
Require a GET, a single visible ASCII target beginning with / and containing
no fragment delimiter (#), HTTP/1.1,
CRLF framing and exactly one nonempty Host. Header names are case-insensitive
ASCII tokens; trim spaces/tabs in values. Reject controls, folded headers,
unknown methods/versions, Transfer-Encoding, empty, nonzero, nondecimal or
duplicate Content-Length (one or more zero digits is valid),
and requests exceeding the 8192-byte limit. Invalid requests receive 400 and
close. Keep alive by default; Connection tokens are comma-separated and
case-insensitive; close wins. Discard subsequent requests after close.

| Path | Status | Content-Type | Body (no newline) |
|---|---|---|---|
| /plaintext | 200 OK | text/plain | Hello, World! |
| /json | 200 OK | application/json | `{"message":"Hello, World!"}` |
| /health | 200 OK | text/plain | OK |
| other | 404 Not Found | text/plain | Not Found |
| malformed | 400 Bad Request | text/plain | Bad Request |

Assemble the JSON body on each request by emitting object punctuation and
serializing the key and value through a string quoting routine. These two
fixed strings contain printable ASCII only: escape double quotes and
backslashes, without a general-purpose control-character encoder. Do not
cache a serialized JSON body or a complete response. Each response
is exactly `HTTP/1.1 STATUS\r\nContent-Type: TYPE\r\nContent-Length: N\r\nConnection: keep-alive\r\n\r\nBODY`
with `close` substituted when applicable, decimal N. No variable headers.
A valid control GET /__stop must send the health response with close and then
exit 0. A failed write closes only that connection. This route is used only after measurement. The harness shuts down
workers one by one on new connections.

## Throughput

Start fresh servers for each measurement. Pin one server to CPU 2 or four
servers individually to 0–3. The [native client](../harness/latency.cpp)
pins thread i to CPU 4+i for both measurements. A placement error fails
the run. Plaintext and JSON use four client threads, 64 connections
and 32 requests per client burst at both worker counts. A server still
handles at most 16 requests per output batch. Health uses one thread and one
connection with one outstanding request, including with four listeners:
it does not measure aggregate four-worker capacity.

All connections must open before releasing a common start gate. Count
complete, byte-validated bursts in a two-second monotonic interval.
There is one burst in flight per connection. Drain and validate the final
burst on each connection without adding it to the numerator (2,048 extra
requests for plaintext and JSON, one for health). Any timeout,
socket error or incorrect response invalidates the sample. The client emits
burst count, window nanoseconds and consumed process CPU nanoseconds.
Record client core usage separately from the servers. Each server's CPU
time and RSS peak are listed in CPU order. Server resource
accounting includes setup and teardown; the throughput window excludes both.
Separate perf runs include drained requests in their own request count.
The [client calibration](../results/diagnostics/http/) records the
connection and burst-size experiments separately. The older wrk c16/p16
receipts measure a different client and concurrency;
do not pool them with these data. This is not an official TFB score.

## Latency

After each throughput run start a fresh server group. Run the same client
in its separate latency mode with the same connection count but **16**
requests per plaintext or JSON batch. This p99 is not the latency of a
32-request throughput burst.
Each connection sends the next batch after receiving the full preceding
response. Compare every response with the wire oracle. No rate correction.
On the same socket, validate and discard the first 32 batches per connection
before collecting latency. An invalid warmup response fails the run.
Record 16,384 further batches, evenly divided among the connections. Count elapsed
time from before sending a batch to receiving its last response. Use the
nearest-rank 99th percentile of 100 ns buckets (upper edges), retaining
the histogram per round. Report the median of these percentiles across
rounds. This is a **16-request batch** for plaintext and JSON, and **one
request** for health. Resource counters describe the throughput run only.
