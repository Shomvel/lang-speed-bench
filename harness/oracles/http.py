"""Wire oracle and closed-loop HTTP client lifecycle. All services remain on guest loopback."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
import re
import signal
import socket
import struct
import subprocess
import tempfile
import time

from harness.measure import cpu_list, hwm, map_cpus, pinned, probes, reap, totals
from harness.build import digest

CLIENT = Path(__file__).resolve().parents[1] / "latency.cpp"
WINDOW_NS = 2_000_000_000
LATENCY_COUNT = 16384
LATENCY_WARMUPS = 32
CASES = [dict(name=f"http/{route}/{workers}w", slug="http", cores=workers, route=route,
              connections=1 if route == "health" else 64, pipeline=1 if route == "health" else 32,
              latency_pipeline=1 if route == "health" else 16)
         for workers in (1, 4) for route in ("plaintext", "json", "health")]


def request(route, close=False):
    return (f"GET /{route} HTTP/1.1\r\nHost: localhost\r\n".encode()
            + (b"Connection: close\r\n" if close else b"") + b"\r\n")


def response(route, close=False):
    media = "application/json" if route == "json" else "text/plain"
    status, body = {"health": ("200 OK", "OK"), "plaintext": ("200 OK", "Hello, World!"),
                    "json": ("200 OK", '{"message":"Hello, World!"}'),
                    "missing": ("404 Not Found", "Not Found"),
                    "bad": ("400 Bad Request", "Bad Request")}[route]
    con = "close" if close else "keep-alive"
    return (f"HTTP/1.1 {status}\r\nContent-Type: {media}\r\nContent-Length: {len(body)}\r\n"
            f"Connection: {con}\r\n\r\n{body}").encode()


def connect(port):
    return socket.create_connection(("127.0.0.1", port), timeout=10)


def read(sock, expected, close=False):
    data = bytearray()
    while len(data) < len(expected):
        block = sock.recv(min(65536, len(expected) - len(data)))
        if not block:
            break
        data.extend(block)
    if data != expected:
        raise ValueError(f"HTTP wire mismatch ({len(data)} vs {len(expected)}): "
                         f"{data[:128]!r} != {expected[:128]!r}")
    if close:
        try:
            if sock.recv(1):
                raise ValueError("extra bytes after Connection: close")
        except ConnectionResetError:
            pass
    return data


def exchange(port, payload, expected):
    with connect(port) as sock:
        sock.sendall(payload)
        return read(sock, expected, close=True)


def sockets(p):
    fds = []
    for path in Path("/proc", str(p.pid), "fd").glob("*"):
        try:
            fds.append(os.readlink(path))
        except FileNotFoundError:
            continue
    return {fd for fd in fds if fd.startswith("socket:")}, any("eventpoll" in x for x in fds)


def established(workers, port):
    # Runtime-internal socket pairs (e.g. the JVM's wakeup channel) are
    # unrelated to this test. Count only live peers on this listener.
    rows = [r.split() for r in Path("/proc/net/tcp").read_text().splitlines()[1:]]
    peers = {"socket:[" + row[9] + "]" for row in rows
             if row[1] == f"0100007F:{port:04X}" and row[3] == "01"}
    return [len(sockets(p)[0] & peers) for p in workers]


class Server:
    def __init__(self, binary, workers, *, dev=False):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.binary = binary
        raw = [2] if workers == 1 else [0, 1, 2, 3]
        self.cpus = map_cpus(raw, dev=dev)
        self.procs = []
        self.stream = tempfile.TemporaryFile()

    def ready(self):
        while time.monotonic() < self.deadline:
            if any(p.poll() is not None for p in self.procs):
                break
            rows = [r.split() for r in Path("/proc/net/tcp").read_text().splitlines()[1:]]
            listening = {"socket:[" + row[9] + "]" for row in rows
                         if row[1] == f"0100007F:{self.port:04X}" and row[3] == "0A"}
            if len(listening) == len(self.cpus):
                for p, cpu in zip(self.procs, self.cpus):
                    fds, epoll = sockets(p)
                    if not epoll or not (fds & listening) or os.sched_getaffinity(p.pid) != {cpu}:
                        break
                else:
                    return
            time.sleep(.01)
        raise RuntimeError(f"{self.binary} did not open {len(self.cpus)} pinned epoll listeners")

    def __enter__(self):
        try:
            self.deadline = time.monotonic() + 10
            for cpu in self.cpus:
                args = pinned(self.binary, ["http", "serve", str(self.port)], str(cpu))
                self.procs.append(subprocess.Popen(args, stdout=self.stream, stderr=self.stream))
            self.ready()
            return self
        except BaseException:
            self.cleanup()
            raise

    def cleanup(self):
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
        self.stream.close()

    def __exit__(self, typ, exc, tb):
        try:
            if typ is not None:
                return
            peaks = [hwm(p.pid) for p in self.procs]
            if any(not peak for peak in peaks):
                raise RuntimeError("server exited during test")
            per_pid = {}
            live = {p.pid: p for p in self.procs}
            while live:
                exchange(self.port, request("__stop"), response("health", True))
                deadline = time.monotonic() + 5
                while True:
                    dead = [p for p in live.values() if os.waitid(
                        os.P_PID, p.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)]
                    if dead:
                        break
                    if time.monotonic() > deadline:
                        raise TimeoutError("missing worker exit after /__stop")
                    time.sleep(.002)
                if len(dead) != 1:
                    raise RuntimeError("unexpected HTTP worker exit")
                proc = dead[0]
                del live[proc.pid]
                per_pid[proc.pid] = reap(proc)
                if proc.returncode:
                    raise RuntimeError(f"HTTP exit {proc.returncode}")
            self.stream.seek(0)
            if diag := self.stream.read(512):
                raise RuntimeError(f"unexpected HTTP stdout/stderr: {diag!r}")
            # wait4 would include the Python harness's pre-exec image here.
            rows = [per_pid[p.pid] for p in self.procs]
            usage = totals(rows)
            del usage["maxrss_kib"]
            self.stats = dict(worker_peaks_kib=peaks, peak_rss_kib=sum(peaks),
                              worker_cpu_s=[r["user_s"] + r["system_s"] for r in rows], **usage)
        finally:
            self.cleanup()


def protocol(server):
    port = server.port
    transcript = hashlib.sha256()
    n = 128 if len(server.procs) == 1 else 96
    with ExitStack() as stack:
        clients = [stack.enter_context(connect(port)) for _ in range(n)]
        for sock in clients:
            sock.sendall(request("health"))
        for sock in clients:
            transcript.update(read(sock, response("health")))
        accepted = established(server.procs, port)
        if sum(accepted) != n or min(accepted) <= 0:
            raise ValueError(f"http distribution: {accepted}")

    def test(data, expected):
        transcript.update(exchange(port, data, expected))

    prefix = b"GET /health HTTP/1.1\r\nHost: x\r\nX-Pad: "
    exact = prefix + b"a" * (8192 - len(prefix) - 4) + b"\r\n\r\n"
    head = b"GET /health HTTP/1.1\r\n"
    invalid = [
        b"POST /health HTTP/1.1\r\nHost: x\r\n\r\n", b"GET / HTTP/1.0\r\nHost: x\r\n\r\n",
        b"GET /a b HTTP/1.1\r\nHost: x\r\n\r\n", b"GET / HTTP/1.1\nHost: x\n\n",
        b"GET / HTTP/1.1\rHost: x\r\n\r\n", head + b"\r\n", head + b"Host: \t\r\n\r\n",
        b"GET /\xff HTTP/1.1\r\nHost: x\r\n\r\n", b"GET /#x HTTP/1.1\r\nHost: x\r\n\r\n",
        b"GET http://x/ HTTP/1.1\r\nHost: x\r\n\r\n", exact[:-4] + b"a\r\n\r\n", b"a" * 8192,
    ]
    for line in [b"GET/health HTTP/1.1", b"GET  /health HTTP/1.1", b"GET /health  HTTP/1.1",
                 b"GET /healthHTTP/1.1", b"GET /health HTTP/1.11"]:
        invalid.append(line + b"\r\nHost: x\r\n\r\n")
    for field in [b"Missing-colon", b": empty-name", b"X: \vbad", b"X: bad\f", b"X: a\x00b",
                  b"Host: y", b" foo: z", b"Content-Length: 1", b"Content-Length: x",
                  b"Content-Length:", b"Content-Length: 0001",
                  b"Content-Length: 0\r\nContent-Length: 0", b"X: \x7f",
                  b"Transfer-Encoding: chunked", b"Bad[Name: y"]:
        invalid.append(head + b"Host: x\r\n" + field + b"\r\n\r\n")
    for data in invalid:
        test(data, response("bad", True))
    test(exact + request("json", True), response("health") + response("json", True))
    test(b"GET /json HTTP/1.1\r\nhoST:\tx\r\nContent-Length: 000\r\n"
         b"cOnNection: Keep-Alive,  CLOse, upgrade\r\n\r\n" + request("plaintext"),
         response("json", True))
    test(request("", True), response("missing", True))
    test(head + b"Host:\t example.test \t\r\n!#$%&'*+-.^_\x60|~: ok\r\nContent-Length: 00\r\n"
         b"Connection: close\r\nConnection: Keep-alive\r\n\r\n" + request("json"),
         response("health", True))
    with connect(port) as sock:
        last = request("plaintext", True)
        sock.sendall(request("json") * 16 + last[:12])
        transcript.update(read(sock, response("json") * 16))
        sock.sendall(last[12:])
        transcript.update(read(sock, response("plaintext", True), True))
    routes = ["health", "plaintext", "json", "missing"] * 274
    test(b"".join(map(request, routes)) + request("health", True),
         b"".join(map(response, routes)) + response("health", True))
    with connect(port) as sock:
        for c in request("json") + request("plaintext", True):
            sock.sendall(bytes([c]))
            time.sleep(.0003)
        transcript.update(read(sock, response("json") + response("plaintext", True), True))
    with connect(port) as slow, ThreadPoolExecutor(1) as pool:
        slow.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
        sends = pool.submit(slow.sendall, request("json") * 50000 + request("health", True))
        time.sleep(.04)
        test(request("health", True), response("health", True))
        transcript.update(read(slow, response("json") * 50000 + response("health", True), True))
        sends.result()
    return dict(accepted=accepted, sha256=transcript.hexdigest(), malformed=len(invalid))


def check(bins, checks, *, dev=False):
    for workers in (1, 4):
        variants = {}
        for name, binary in bins.items():
            with Server(binary, workers, dev=dev) as server:
                result = protocol(server)
            variants[name] = dict(**result, exit=[p.returncode for p in server.procs])
        if len({x["sha256"] for x in variants.values()}) != 1:
            raise ValueError("inconsistent HTTP transcript")
        ref = "cpp" if "cpp" in variants else next(iter(variants))
        checks.append(dict(workload="http", mode="protocol", cores=workers, variants=variants,
                           sha256=variants[ref]["sha256"], reject=False))
    return [case.copy() for case in CASES]


def parse_wrk(text):
    if "Socket errors:" in text or "Non-2xx or 3xx" in text:
        raise ValueError(f"wrk errors: {text}")
    rps = re.search(r"^Requests/sec:\s+([0-9]+(?:\.[0-9]+)?)\s*$", text, re.M)
    requests = re.search(r"([0-9]+) requests in ", text)
    if not rps or not requests or not float(rps[1]) or not int(requests[1]):
        raise ValueError(f"invalid wrk output: {text}")
    return dict(rps=float(rps[1]), requests=int(requests[1]))


def prepare(scratch, cases):
    """Build the one load generator shared by every server."""
    client = scratch / "latency"
    cmd = ["clang++", "-std=c++20", "-O3", "-pthread", "-fno-exceptions", "-fno-rtti",
           str(CLIENT), "-o", str(client)]
    subprocess.run(cmd, check=True, timeout=120)
    for case in cases:
        case["client"] = client
        for label, fn in [("request", request), ("response", response)]:
            for prefix, size in [("", case["latency_pipeline"]), ("throughput_", case["pipeline"])]:
                path = scratch / f"{case['route']}.{prefix}{label}"
                path.write_bytes(fn(case["route"]) * size)
                case[prefix + label] = path
    return dict(command=cmd, sha256=digest(client), samples=LATENCY_COUNT,
                bucket_ns=100, method="closed loop, nearest rank, upper bucket edge",
                throughput_ns=WINDOW_NS, warmup_batches_per_connection=LATENCY_WARMUPS,
                client_cpus=[4, 5, 6, 7], cases={c["name"]: dict(connections=c["connections"],
                    pipeline=c["pipeline"], latency_pipeline=c["latency_pipeline"],
                    threads=min(4, c["connections"])) for c in cases})


def percentile(histogram):
    total = 0
    previous = 0
    p99 = None
    for upper, count in histogram:
        if type(upper) is not int or upper <= previous or type(count) is not int or count < 1:
            raise ValueError("invalid latency histogram")
        previous = upper
        total += count
        if p99 is None and total * 100 >= 99 * LATENCY_COUNT:
            p99 = upper / 10
    if total != LATENCY_COUNT:
        raise ValueError("incomplete latency histogram")
    return p99


def latency(binary, case, *, dev=False):
    clients = case["connections"]
    client_cpus = cpu_list(map_cpus([4, 5, 6, 7], dev=dev)) if dev else "4-7"
    with Server(binary, case["cores"], dev=dev) as server:
        args = ["taskset", "-c", client_cpus, case["client"], str(server.port), str(min(clients, 4)),
                str(clients), str(LATENCY_COUNT // clients), case["request"], case["response"],
                str(LATENCY_WARMUPS)]
        result = subprocess.run(args, capture_output=True, check=True, timeout=15)
    if result.stderr or len(result.stdout) != 8 * LATENCY_COUNT:
        raise ValueError(f"bad latency capture: {len(result.stdout)} bytes, {result.stderr[:200]!r}")
    bins = Counter((ns + 99) // 100 for ns, in struct.iter_unpack("<Q", result.stdout))
    histogram = sorted(bins.items())
    return dict(p99_us=percentile(histogram), latency_100ns=histogram)


def parse_throughput(raw, case, *, window_cpu=False):
    """The native client drains and validates one unscored batch per connection."""
    pattern = r"([1-9]\d*) ([1-9]\d*) ([1-9]\d*)"
    m = re.fullmatch(pattern + (r" ([1-9]\d*)" if window_cpu else "") + "\n", raw)
    if not m:
        raise ValueError("invalid throughput receipt")
    batches, window, cpu, *server = map(int, m.groups())
    if window != WINDOW_NS:
        raise ValueError("wrong throughput window")
    requests = batches * case["pipeline"]
    usage = dict(server_window_ns=server[0], server_cores=server[0] / window) if window_cpu else {}
    return dict(requests=requests, rps=requests * 1e9 / window, **usage,
                client_cpu_s=cpu / 1e9, client_cores=cpu / window,
                drained_requests=case["connections"] * case["pipeline"])


def sample(binary, case, events=None, *, dev=False, window_cpu=False):
    client_cpus = cpu_list(map_cpus([4, 5, 6, 7], dev=dev)) if dev else "4-7"
    with Server(binary, case["cores"], dev=dev) as server, tempfile.TemporaryFile() as perf_data:
        proc = None
        if events:
            ids = ",".join(str(p.pid) for p in server.procs)
            proc = subprocess.Popen(["taskset", "-c", client_cpus, "perf", "stat", "-x,", "-e",
                                     ",".join(events), "-p", ids], stderr=perf_data)
            time.sleep(.15)
        clients = case["connections"]
        args = ["taskset", "-c", client_cpus, case["client"], str(server.port), str(min(clients, 4)),
                str(clients), "throughput", case["throughput_request"], case["throughput_response"]]
        if window_cpu:
            args.extend(str(p.pid) for p in server.procs)
        try:
            start = time.monotonic_ns()
            job = subprocess.run(args, text=True, capture_output=True, timeout=15, check=True)
            elapsed = (time.monotonic_ns() - start) / 1e9
        finally:
            if proc:
                proc.send_signal(signal.SIGINT)
                proc.wait(timeout=10)
        if job.stderr:
            raise ValueError(f"throughput diagnostic: {job.stderr}")
        load = parse_throughput(job.stdout, case, window_cpu=window_cpu)
        if proc:
            perf_data.seek(0)
            text = perf_data.read().decode()
            counters = {f[2].split(":")[0]: int(f[0]) for line in text.splitlines()
                        if len(f := line.split(",")) > 2 and f[0].isdigit()}
            if not set(events).issubset(counters):
                raise ValueError(f"cannot profile servers: {text}")
            # perf covers the complete process, including the drained batches.
            load["requests"] += load["drained_requests"]
            load["throughput"] = job.stdout
            return {key: counters[key] for key in events}, load
    if not window_cpu:
        load["server_cores"] = (server.stats["user_s"] + server.stats["system_s"]) / elapsed
    extra = probes(case, dev=dev) if not dev else {}
    return dict(wall_s=elapsed, **load, **server.stats,
                throughput=job.stdout, **extra, **latency(binary, case, dev=dev))
