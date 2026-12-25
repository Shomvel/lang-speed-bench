"use strict";
const net = require("node:net");
const BAD = 0,
  MISSING = 1,
  PLAIN = 2,
  JSON_ROUTE = 3,
  HEALTH = 4,
  STOP = 5,
  CLOSE = 8;
const lengths = ["11", "9", "13", "27", "2", "2"];
const bodies = ["Bad Request", "Not Found", "Hello, World!", "", "OK", "OK"];
function token(c) {
  return (
    (c >= 97 && c <= 122) ||
    (c >= 65 && c <= 90) ||
    (c >= 48 && c <= 57) ||
    "!#$%&'*+-.^_\x60|~".includes(String.fromCharCode(c))
  );
}
function space(c) {
  return c === 32 || c === 9;
}
function matches(b, start, end, s, fold = false) {
  if (end - start !== s.length) return false;
  for (let i = 0; i < s.length; i++) {
    let c = b[start + i];
    if (fold && c >= 65 && c <= 90) c += 32;
    if (c !== s.charCodeAt(i)) return false;
  }
  return true;
}
function headerLen(b, start, limit, scan) {
  for (let i = start + scan; i < limit; i++) {
    if (b[i] === 13 && i + 1 < limit && b[i + 1] !== 10) return -1;
    if (b[i] === 10) {
      if (i === start || b[i - 1] !== 13) return -1;
      if (i >= start + 3 && b[i - 2] === 10 && b[i - 3] === 13) return i + 1;
    }
  }
  return 0;
}
function parseRequest(b, start, end) {
  if (end - start < 5 || !matches(b, start, start + 5, "GET /")) return BAD;
  let p = start + 5;
  while (p < end && b[p] !== 32) {
    const c = b[p++];
    if (c < 33 || c > 126 || c === 35) return BAD;
  }
  const pathEnd = p;
  if (end - p < 13 || !matches(b, p, p + 11, " HTTP/1.1\r\n")) return BAD;
  p += 11;
  let host = false,
    length = false,
    flags = 0;
  while (p < end - 2) {
    const name = p;
    while (p < end && token(b[p])) p++;
    if (p === name || p === end || b[p] !== 58) return BAD;
    const colon = p++;
    let left = p;
    while (p < end && b[p] !== 13) {
      const c = b[p++];
      if ((c < 32 && c !== 9) || c === 127) return BAD;
    }
    let right = p;
    p += 2;
    while (left < right && space(b[left])) left++;
    while (right > left && space(b[right - 1])) right--;

    if (matches(b, name, colon, "host", true)) {
      if (host || left === right) return BAD;
      host = true;
    } else if (matches(b, name, colon, "transfer-encoding", true)) return BAD;
    else if (matches(b, name, colon, "content-length", true)) {
      if (length || left === right) return BAD;
      for (let i = left; i < right; i++) if (b[i] !== 48) return BAD;
      length = true;
    } else if (matches(b, name, colon, "connection", true)) {
      while (!flags && left < right) {
        let comma = left;
        while (comma < right && b[comma] !== 44) comma++;
        let last = comma;
        while (left < last && space(b[left])) left++;
        while (last > left && space(b[last - 1])) last--;
        if (matches(b, left, last, "close", true)) flags = CLOSE;
        left = comma + 1;
      }
    }
  }
  if (!host || p !== end - 2) return BAD;
  if (matches(b, start + 4, pathEnd, "/plaintext")) return PLAIN | flags;
  if (matches(b, start + 4, pathEnd, "/json")) return JSON_ROUTE | flags;
  if (matches(b, start + 4, pathEnd, "/health")) return HEALTH | flags;
  if (matches(b, start + 4, pathEnd, "/__stop")) return STOP | CLOSE;
  return MISSING | flags;
}

class Client {
  constructor() {
    this.input = Buffer.alloc(8192);
    this.output = Buffer.alloc(4096);
    this.socket = null;
  }
  append(s) {
    this.queued += this.output.write(s, this.queued, "ascii");
  }
  quote(s) {
    this.output[this.queued++] = 34;
    for (let i = 0; i < s.length; i++) {
      const c = s.charCodeAt(i);
      if (c === 34 || c === 92) this.output[this.queued++] = 92;
      this.output[this.queued++] = c;
    }
    this.output[this.queued++] = 34;
  }
  response(request) {
    const route = request & 7;
    this.close = !!(request & CLOSE) || route === BAD;
    this.stop = route === STOP;
    this.append(
      route === BAD
        ? "HTTP/1.1 400 Bad Request\r\n"
        : route === MISSING
          ? "HTTP/1.1 404 Not Found\r\n"
          : "HTTP/1.1 200 OK\r\n",
    );
    this.append(
      route === JSON_ROUTE
        ? "Content-Type: application/json\r\n"
        : "Content-Type: text/plain\r\n",
    );
    this.append("Content-Length: ");
    this.append(lengths[route]);
    this.append(
      this.close
        ? "\r\nConnection: close\r\n\r\n"
        : "\r\nConnection: keep-alive\r\n\r\n",
    );
    if (route === JSON_ROUTE) {
      this.append("{");
      this.quote("message");
      this.append(":");
      this.quote("Hello, World!");
      this.append("}");
    } else this.append(bodies[route]);
  }
  batch() {
    let start = 0;
    for (let n = 0; n < 16 && !this.close; n++) {
      const end = headerLen(this.input, start, this.used, this.scan);
      this.scan = 0;
      if (end < 0 || (end === 0 && this.used - start === 8192)) {
        this.response(BAD);
        break;
      }
      if (!end) {
        this.scan = Math.max(0, this.used - start - 1);
        break;
      }
      this.response(parseRequest(this.input, start, end));
      start = end;
    }
    if (start > 0) {
      this.input.copyWithin(0, start, this.used);
      this.used -= start;
    }
  }
  attach(socket) {
    this.socket = socket;
    this.scan = this.used = this.queued = 0;
    this.close = this.stop = false;
    socket.setNoDelay(true);
    socket.on("error", () => socket.destroy());
    const release = () => {
      if (this.socket === socket) this.socket = null;
    };
    socket.on("close", release);
    // Keep a single batch in flight. The socket owns output up to its
    // write callback, including partial writes and kernel backpressure.
    const sent = (err) => {
      if (this.socket !== socket) return;
      if (err) return socket.destroy();
      if (this.close) {
        const stop = this.stop;
        socket.end(() => {
          if (stop) process.exit(0);
          else socket.destroy();
        });
        return;
      }
      this.queued = 0;
      pump();
    };
    const pump = () => {
      if (this.socket !== socket || socket.destroyed || this.queued) return;
      while (true) {
        this.batch();
        if (this.queued) {
          socket.write(this.output.subarray(0, this.queued), sent);
          return;
        }
        const n = Math.min(8192 - this.used, socket.readableLength);
        // A zero-length readable may signal FIN. Reading zero lets the
        // stream publish EOF even when the last request drained it exactly.
        const data = socket.read(n);
        if (!data || data.length === 0) return;
        this.input.set(data, this.used);
        this.used += data.length;
      }
    };
    socket.on("readable", pump);
    socket.on("end", () => {
      if (this.socket === socket && !this.queued) {
        release();
        socket.destroy();
      }
    });
  }
}

module.exports = function serve(port) {
  if (!/^\d+$/.test(port) || +port < 1 || +port > 65535)
    throw new RangeError("bad port");
  const slots = Array.from({ length: 128 }, () => new Client());
  const server = net.createServer({ highWaterMark: 8192 }, (socket) => {
    const slot = slots.find((c) => c.socket === null);
    if (slot) slot.attach(socket);
    else socket.destroy();
  });
  server.on("error", () => process.exit(2));
  server.listen({
    host: "127.0.0.1",
    port: +port,
    backlog: 128,
    reusePort: process.platform === "linux",
  });
};
