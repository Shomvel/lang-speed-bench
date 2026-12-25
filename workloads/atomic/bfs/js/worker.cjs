"use strict";
const { isMainThread, parentPort, workerData } = require("node:worker_threads");

function step(graph, level, lane, lanes) {
  const { offsets, neighbors } = graph;
  const { marks, frontier, bits, size, depth, bottom } = level;
  const total = bottom ? marks.length : size;
  const begin = Math.floor((total * lane) / lanes),
    end = Math.floor((total * (lane + 1)) / lanes);
  let found = new Uint32Array(256),
    count = 0,
    work = 0;
  function claim(v) {
    if (Atomics.load(marks, v) !== 0) return false;
    if (lanes === 1) Atomics.store(marks, v, depth);
    else if (Atomics.compareExchange(marks, v, 0, depth) !== 0) return false;
    if (count === found.length) {
      const larger = new Uint32Array(count * 2);
      larger.set(found);
      found = larger;
    }
    found[count++] = v;
    return true;
  }
  if (bottom) {
    for (let v = begin; v < end; v++) {
      if (Atomics.load(marks, v) !== 0) continue;
      const limit = offsets[v + 1];
      for (let j = offsets[v]; j < limit; j++) {
        const u = neighbors[j];
        if (bits[u >>> 5] & (1 << (u & 31))) {
          claim(v);
          break;
        }
      }
    }
  } else {
    for (let i = begin; i < end; i++) {
      const u = frontier[i],
        limit = offsets[u + 1];
      for (let j = offsets[u]; j < limit; j++) {
        const v = neighbors[j];
        if (claim(v)) work += offsets[v + 1] - offsets[v];
      }
    }
  }
  return { found: found.subarray(0, count), work };
}

if (!isMainThread) {
  const { graph, lane } = workerData;
  parentPort.on("message", (level) => {
    const batch = step(graph, level, lane, 4);
    parentPort.postMessage(batch, [batch.found.buffer]);
  });
}
module.exports = step;
