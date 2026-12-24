# 03 · HTTP/1.1 over loopback

Start one process per worker with `http serve PORT`. Bind 127.0.0.1 with
SO_REUSEADDR and SO_REUSEPORT and backlog 128; no other interfaces. One level
triggered epoll loop per process. Each has 128 connection slots, each with
8 KiB input and 4 KiB output storage and partial-write offsets. Read up to the
remaining capacity, parse complete headers and generate up to 16 responses per
batch. Process buffered work before waiting for more input. Preserve partial
headers and unsent data; stop reading while the peer is backpressured.
Enable TCP_NODELAY on peers where supported. No HTTP library.

The measured protocol is a strict, bodyless HTTP/1.1 subset. Slice the request
line and headers directly out of the receive buffer; route by exact path.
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
serializing the key and value through a string quoting routine. Each response
is exactly `HTTP/1.1 STATUS\r\nContent-Type: TYPE\r\nContent-Length: N\r\nConnection: keep-alive\r\n\r\nBODY`
with `close` substituted when applicable, decimal N. No variable headers.
A valid control GET /__stop must send the health response with close and then
exit 0. This route is used only after measurement. The harness shuts down
workers one by one on new connections.

Use the pinned TechEmpower pipeline script with wrk --latency for 2 s per
sample: 4 threads, c16/p16 for plaintext and JSON; 1 thread, c1/p1 for health.
Start fresh servers each time; exclude listener startup and shutdown from
throughput. Run one worker on CPU 2 and four workers
on CPUs 0–3 (one core per worker); wrk runs on CPUs 4–7. The four-worker health
case still measures a single connection. Reject socket, timeout, non-2xx and
protocol errors. This is a workload inspired by TFB, not an official TFB score.
The latency distribution is wrk's: pipelined measurements cover a batch.
Do not interpret its p99 as the latency of one independent request.
