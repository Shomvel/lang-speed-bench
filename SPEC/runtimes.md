# Runtime comparison (runtime-v1)

`./bench run --runtimes` compares ten configurations in **one** offline
x86-64-v3 Linux guest. It includes the five [native builds](rules.md) and
the five below. Use a fresh run to compare them; do not splice in native
columns from another guest. Omitting the switch keeps paired-v2.

| ID | Locked toolchain | Build and invocation |
|---|---|---|
| `go` | Go 1.25.4 | `GOAMD64=v3 CGO_ENABLED=0 go build`, no PGO, static ELF |
| `java` | Temurin 25.0.1+8 | `javac --release 21 -g:none`, JAR, `java -Xmx6g -jar` |
| `js` | Node.js 22.21.1 | `node` on the CommonJS driver |
| `js-bun` | Bun 1.3.11 | `bun run` on the same driver |
| `js-bun-aot` | Bun 1.3.11 | `bun build --compile --bytecode`, execute the resulting file |

The AOT step generates **bytecode**, not ahead-of-time native code for
the application. The standalone file contains Bun, its JS engine, the
application and the BFS worker when selected. Bun can still JIT. See the
[exact plans](../harness/runtime_contract.py) and [distribution and tool
hashes](../env/runtimes.lock.json). The harness compares all staged JS input
files before building, including the generated driver. The three variants
have no separate implementations or npm dependencies.

## What is compared

The workload specifications, oracle digests, output contract, core masks
and work limits still apply. A full run checks **98 invocations per build**
(26 expected rejections) before profiling or timing any of the 36 cases.
The runtime builds use memory-safe application code. The `safe` label does
not promise checked integer overflow or identical exception semantics.
The pinned runtimes may use their own allocator, garbage collection,
background threads, host CPU dispatch and normal JIT. They share the
worker CPU mask. No external implementation of a measured algorithm,
guest-code JIT, cached answers or trained profiles are allowed.

- **File workloads:** time from fork through exit, including reads, module
  loading, parsing, allocation, compilation by the VM, output and shutdown.
  Java, Node and Bun source use a small shell launcher that replaces itself
  with the runtime via `exec`. Warmups start separate processes. This measures
  fresh invocations, not long-lived VM throughput.
- **HTTP:** use fresh listeners for throughput and again for latency. The
  [client](../harness/latency.cpp) reads each listener's process CPU clock
  around the same two-second window as its own. Sum the differences as
  `server_window_ns` and divide by 2,000,000,000 for the server load check.
  Clock read order and wakeup latency can introduce small endpoint errors.
  Retain full-lifetime `wait4` CPU separately. The two clocks include JIT
  and GC work in the window. Health keeps its single connection.
- **BFS:** the caller and three helpers share CPUs 0–3. After two warmups,
  30 diagnostic rounds rotate all five modes, giving 1,500 extra invocations
  outside the score. The [same drift and spread checks](05-bfs.md#separate-diagnostics)
  apply. The seven additional passes can include changes in JIT and GC
  within that process.

## Schedule and reporting

Discard two warmups per case and build. Use 30 or 50 rounds (three or
five cycles). For sorted build IDs, the offsets in a row are
`0,+1,-1,+2,-2,+3,-3,+4,-4,+5` modulo ten. Shift by one each round and
reverse rows on alternate cycles. Each cycle places every build once in
every position and each ordered pair once in adjacent positions within a
row. Retain all **10,800** or **18,000** samples for a full run.

Use the [paired-v2 estimator and stability gates](rules.md#paired-comparisons-paired-v2)
with the HTTP CPU definition above. `report.md` and the cases CSV show
individual comparisons. For each workload, `./bench summary` and the speed
chart take the geometric mean only over cases with a reportable ratio for
**every** build. Coverage is shared cases / total cases. If none qualify,
withhold the row. `./bench summary DIR --json` lists the exact `common_cases`.
No measurement is trimmed from the receipt.

The build clock covers the commands in each plan on CPUs 0–7. Go starts
with a private empty build cache. Java compiles all classes, then only the
edited driver on rebuild, packaging the classes each time. Bun standalone
rebundles on edit. Node and Bun source have no build step and report null
times. The measured product always comes from the clean build.

Use `bytes` for delivered size. For source this sums the entry file and
modules; `sha256` covers the driver and `modules` lists the other hashes.
JAR and source omit the runtime, the Go ELF includes its runtime and the
Bun executable includes its engine. Do not compare these as application
machine-code sizes. Only the native and Go ELFs have stripped sizes,
application disassembly and text-section measurements. A missing symbol
or counter is not zero.

## Implementation alignment

The workloads use `go/`, `java/` and a shared `js/` alongside the native
sources. The following choices matter when interpreting time or RSS:

| Workload | Aligned work and runtime differences |
|---|---|
| [Inflate](01-zlib.md) | Build the 512-entry prefix table and secondary tables, copy overlapping matches forwards and compute CRC32. JS uses a 32-bit bit buffer: the largest request is 16 bits plus at most seven bits of lookahead. |
| [JSON](02-jq.md) | Iterative four-word tape, depth limit 512, same output reservations and four-process sharding. Java returns a buffer view to avoid copying the whole output just to trim it. No host JSON parser. |
| [HTTP](03-http.md) | Go uses epoll, Java uses a nonblocking selector, JS uses raw TCP streams. Application code owns the parser, routing, JSON serialization, 128 slots, 8 KiB input, 4 KiB output and 16-response batch limit. JS waits for the write callback before reusing the buffer. Its 8 KiB high-water mark is a hint: runtime streams can prefetch more, even when the application buffer is full. |
| [B+ tree](04-btree.md) | Both 8- and 16-byte keys retain all bits. Pages have 32 slots, split at 16, borrow, merge and recycle. Go specializes the key type; Java and JS use flat arrays. JS uses BigInt for full-width fields. |
| [BFS](05-bfs.md) | Same owned CSR, 15/18 thresholds, lane-local queues and lane-order merge. Go and JS atomics can impose stronger ordering; JS addresses each 64-bit bitmap word as two 32-bit halves. Worker startup and joining are timed. |
| [Raster](06-raster2d.md) | Three levels of cubic subdivision, insertion-sorted crossings, 4×4 sampling and 16×16 tiles. JS explicitly rounds single-precision operations with `Math.fround`. |
| [SAT](07-cdcl-sat.md) | Two watched literals, FIFO propagation, first-UIP analysis, integer VSIDS, matching restart and learned-clause schedules. |
| [Wasm](08-mini-wasm.md) | Decode, validate, link and interpret MVP instructions in application code, including traps and resource limits. The new implementations reserve space for 262,144 stack slots plus a guard; native stacks grow on demand. Reservation need not equal resident memory. |
| [SQL](09-mini-sql.md) | Build the same indexes, parse and bind statements, execute the 1,024-row vector pipeline, hash joins, aggregation and bounded TopK. JS uses exact 64-bit arithmetic for wide values, including values above 2⁵³. |
| [Resolver](10-mini-uv.md) | Decode the index, use the same capacity hints and finite-domain conflict resolution, and start each project with fresh solver state. No external package manager. |

The [untimed replay](../results/diagnostics/runtime-v1/) at `c9513a7`
matched the [native
CoreMark trace](../results/diagnostics/implementation/wasm-trace.md):
14,922,339 events (opcode, PC, stack height, frame depth), SHA-256
`2abd3b3d03814b00e40bc1dd7b18a833bcc892a2e7792ef6621a52fc71030a91`.
The spec decoder encountered all 172 MVP opcodes; CoreMark executed 56.
Both B+ tree key widths also matched the 20 event categories on 18 inputs
(3,305,855 events counting each input once). The traces used instrumented
copies on macOS arm64, separate from the Linux measurements. They test
work alignment, not performance.
