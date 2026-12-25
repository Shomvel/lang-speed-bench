"use strict";
const { Worker } = require("node:worker_threads");
const { once } = require("node:events");
const path = require("node:path");
const step = require("./worker.cjs");

function check(ok) {
  if (!ok) throw new RangeError("invalid CSR");
}
function shared(n) {
  return new Uint32Array(new SharedArrayBuffer(n * 4));
}

async function walk(graph, root, team, out) {
  const { offsets, neighbors } = graph,
    n = offsets.length - 1;
  const marks = shared(n),
    frontier = shared(n);
  // A u64 bitmap addressed by halves, without converting through Number.
  const bits = shared(2 * Math.ceil(n / 64));
  frontier[0] = root;
  Atomics.store(marks, root, 1);
  const level = { marks, frontier, bits, depth: 1, bottom: false, size: 1 };
  const histogram = [];
  let remaining = neighbors.length,
    scout = offsets[root + 1] - offsets[root],
    visited = 0;
  while (level.size) {
    const previous = level.size;
    histogram.push(previous);
    visited += previous;
    if (scout > Math.floor(remaining / 15)) level.bottom = true;
    if (level.bottom) {
      bits.fill(0);
      for (let i = 0; i < previous; i++) {
        const v = frontier[i];
        bits[v >>> 5] |= 1 << (v & 31);
      }
    } else remaining -= scout;
    level.depth++;
    const batches = [];
    if (team.length) {
      const pending = team.map((worker) => {
        const done = once(worker, "message");
        worker.postMessage(level);
        return done;
      });
      batches.push(step(graph, level, 0, 4));
      for (const [batch] of await Promise.all(pending)) batches.push(batch);
    } else batches.push(step(graph, level, 0, 1));
    // All readers have finished with this level. Merge in lane order.
    level.size = scout = 0;
    for (const { found, work } of batches) {
      frontier.set(found, level.size);
      level.size += found.length;
      scout += work;
    }
    if (
      level.bottom &&
      level.size < previous &&
      level.size <= Math.floor(n / 18)
    ) {
      level.bottom = false;
      scout = 1;
    }
  }
  out.push(root, n - visited, histogram.length);
  for (const count of histogram) out.push(count);
}

module.exports = async function bfs(mode, data) {
  const parallel = mode === "4t" || mode === "4tx8";
  check(parallel || mode === "1t" || mode === "1tx8" || mode === "decode");
  check(data.length >= 16 && data.readUInt32LE(0) === 0x31534642);
  const n = data.readUInt32LE(4),
    m = data.readUInt32LE(8),
    k = data.readUInt32LE(12);
  check(
    n > 0 &&
      n <= 1 << 22 &&
      m <= 1 << 28 &&
      k > 0 &&
      k <= 64 &&
      data.length === 4 * (5 + k + n + m),
  );
  const roots = new Uint32Array(k);
  let p = 16;
  for (let i = 0; i < k; i++, p += 4) {
    const v = data.readUInt32LE(p);
    check(v < n);
    roots[i] = v;
  }
  const offsets = shared(n + 1),
    neighbors = shared(m);
  for (let i = 0; i <= n; i++, p += 4) {
    const x = data.readUInt32LE(p);
    check(x <= m && (!i ? x === 0 : x >= offsets[i - 1]));
    offsets[i] = x;
  }
  check(offsets[n] === m);
  for (let i = 0; i < m; i++, p += 4) {
    const v = data.readUInt32LE(p);
    check(v < n);
    neighbors[i] = v;
  }
  if (mode === "decode") return data.subarray(0, 16);
  const passes = mode.endsWith("x8") ? 8 : 1;
  const graph = { offsets, neighbors },
    out = [],
    team = [];
  try {
    if (parallel) {
      // A compiled Bun worker is an additional embedded entry point.
      const embedded =
        typeof Bun !== "undefined" && Bun.main.startsWith("/$bunfs/");
      const file = embedded
        ? "./bfs/worker.cjs"
        : path.join(__dirname, "worker.cjs");
      for (let lane = 1; lane <= 3; lane++)
        team.push(new Worker(file, { workerData: { graph, lane } }));
    }
    for (let pass = 0; pass < passes; pass++) {
      for (const root of roots) await walk(graph, root, team, out);
    }
  } finally {
    if (team.length) {
      // Bun drops the last worker's event-loop reference before delivering
      // its close event. Keep the parent alive until all three have joined.
      const deadline = setTimeout(() => process.exit(2), 30000);
      try {
        await Promise.all(team.map((worker) => worker.terminate()));
      } finally {
        clearTimeout(deadline);
      }
    }
  }
  const bytes = Buffer.alloc(4 * out.length);
  for (let i = 0; i < out.length; i++) bytes.writeUInt32LE(out[i], 4 * i);
  return bytes;
};
