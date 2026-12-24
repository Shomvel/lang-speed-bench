# Selecting the HTTP client load

The [protocol](../../../SPEC/03-http.md) uses **64 connections, four client
threads and a 32-request throughput burst** for both plaintext and JSON.
The server processes at most 16 requests per output batch. The separate
latency probe measures a 16-request batch. Health stays at one connection
and one request.

Three offline guests tested the client settings. Compare observations **within
each experiment**. All used the same native client binary, CPU 0–3 for
four servers and 4–7 for the client. See [build and export digests](collection.json).
Every window used fresh server processes with no warmups. The client opened
all connections before the start gate, compared every response byte and
counted complete bursts in two seconds. It drained one additional burst
per connection without counting it.

## Connections

[35 windows](connections.csv) at [0447684](https://github.com/Shomvel/lang-speed-bench/tree/0447684a3fb4c75e5a4d8fb97add41aa5d0dba6c)
used the combined ten-workload binaries, with 16 requests per burst.
These are ranges across five builds, one trial per setting. The CSV also
includes one single-connection health check per build.

| Connections | Plaintext Mreq/s | JSON Mreq/s | Plaintext server cores | JSON server cores |
|---:|---:|---:|---:|---:|
| 16 | 4.31–5.67 | 4.48–5.19 | 3.00–3.96 | 3.47–3.78 |
| 64 | 5.92–6.20 | 5.85–6.05 | 3.93–3.96 | 3.92–3.97 |
| 128 | 5.89–6.18 | 5.61–5.83 | 3.85–3.92 | 3.89–3.95 |

Moving from 16 to 64 connections improved server occupancy. Going to 128
did not consistently improve throughput. At 64 connections seven of ten
windows used at least 3.6 client cores, so we tested larger client bursts.

## Requests per burst

[120 windows](bursts.csv) at [e804ca5](https://github.com/Shomvel/lang-speed-bench/tree/e804ca580744f5047c2c85bd3e8960e2475133d2)
used the zlib + HTTP subset with 64 connections. Five builds × two routes
× three depths × two client thread counts gives 60 conditions. Run once
forward and once in reverse, keeping two- and four-thread trials adjacent.
Each client burst consisted of 1, 2 or 4 copies of the same 16-request
payload, validated against the corresponding repeated response. The
first three data columns below cover the 20 four-thread windows per
depth. The last column compares 20 adjacent pairs.

| Requests | Client cores, median | Server cores, median | Windows meeting both targets | Median throughput ratio, 4 vs 2 client threads |
|---:|---:|---:|---:|---:|
| 16 | 3.584 | 3.930 | 10/20 | 1.835 |
| 32 | 2.899 | 3.956 | 18/20 | 1.351 |
| 64 | 2.286 | 3.950 | 18/20 | 0.846 |

The rule chosen before the run was to prefer a smaller burst that keeps
median client use below 3.6 cores and server use at or above 3.8 cores in
at least eight of ten build/route pairs. Compute each pair's two medians
over the forward and reverse trials. At 16, 32 and 64 requests, 6, 8 and
8 pairs qualified respectively. Prefer 64 over a qualifying 32 only if
at least eight pairs gain more than 5% throughput in **both** passes.
None did. All 20 four-thread windows at 32 requests used less than 3.6
client cores. The choice applies to every build.

The CSV records process CPU across the two-second client interval. Server
cores use lifetime user + system time divided by client invocation time,
including startup and drain. Per-worker samples use OS ticks around the
client invocation; per-worker connection counts come from a midpoint
snapshot. All snapshots accounted for 64 connections. A slow window
can affect all workers: in row 113 (zero-based), the four servers held
19, 14, 14 and 17 connections and used only 0.39–0.45 cores each.
No observation was removed. These checks show observed client headroom;
they cannot rule out scheduling or loopback effects.

## Can one client thread still be saturated?

The [20 additional windows](threads.csv) at [7e629b3](https://github.com/Shomvel/lang-speed-bench/tree/7e629b3cdc767561ce19db34f9b03e21e985959a)
used HTTP-only builds with the selected 64 connections, four client
threads and 32-request bursts. Test each build on plaintext and JSON,
then reverse the ten-window order. Observe the unmodified client and
servers from a separate process. The client leader slept through the
observed interval. All 40 snapshots accounted for 64 connections,
with 11–22 per server.

| CPU use in cores | Minimum | Median | Maximum |
|---|---:|---:|---:|
| Client workers (80 intervals) | 0.6438 | 0.7248 | 0.8275 |
| Busiest worker per window | 0.7063 | 0.7504 | 0.8275 |
| Busiest worker by Linux scheduler time | 0.7139 | 0.7509 | 0.8236 |
| Whole client during throughput | 2.7745 | 2.8899 | 3.0067 |
| Whole server group, lifetime CPU / client elapsed | 3.9161 | 3.9530 | 3.9869 |

Read user and system ticks from each Linux task's `stat` at about 0.2
and 1.8 seconds after launch. Let T be the tick difference, D the time
between read midpoints in seconds and B the sum of both read durations.
At 100 ticks/s, CPU use is T / (100 × D). Allowing two ticks and both
read brackets gives an upper estimate of (T + 2) / (100 × (D − B/2)).
The largest such estimate was 0.8401 core. None reached the exploratory
0.90 or 0.95 thresholds. A separate `schedstat` runtime calculation differed
by at most 0.0104 core per client thread. Client indices are in thread ID
order, not fixed CPU assignments. Server indices 1–4 correspond to CPUs
0–3. Tick rounding can put an individual server reading slightly above one.

This check addresses sustained CPU use over about 1.6 seconds. It cannot
rule out brief stalls, queueing, observer effects or another bottleneck.
All three experiments are separate from the scored measurements.
