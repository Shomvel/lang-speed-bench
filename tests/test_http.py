from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness.oracles import http
from harness.oracles.http import parse_throughput, parse_wrk, percentile


class NativeReceipts(unittest.TestCase):
    def test_independent_throughput_and_latency_payloads(self):
        with tempfile.TemporaryDirectory() as directory:
            scratch = Path(directory)
            cases = [case.copy() for case in http.CASES]
            (scratch / "latency").touch()
            with patch.object(http.subprocess, "run"):
                client = http.prepare(scratch, cases)
            for case in cases:
                route = case["route"]
                cfg = client["cases"][case["name"]]
                burst, latency = (1, 1) if route == "health" else (32, 16)
                self.assertEqual((cfg["pipeline"], cfg["latency_pipeline"]), (burst, latency))
                for field, payload in (("request", http.request(route)), ("response", http.response(route))):
                    self.assertEqual(case[field].read_bytes(), payload * latency)
                    self.assertEqual(case["throughput_" + field].read_bytes(), payload * burst)

    def test_runtime_client_receipt_uses_the_same_window_for_both_clocks(self):
        case = dict(connections=64, pipeline=16)
        raw = "125000 2000000000 5600000000 3800000000\n"
        load = parse_throughput(raw, case, window_cpu=True)
        self.assertEqual((load["client_cores"], load["server_cores"]), (2.8, 1.9))
        with self.assertRaises(ValueError):
            parse_throughput(raw, case)
        with self.assertRaises(ValueError):
            parse_throughput("125000 2000000000 5600000000\n", case, window_cpu=True)

    def test_only_completed_batches_count_towards_throughput(self):
        case = dict(connections=64, pipeline=16)
        load = parse_throughput("125000 2000000000 5600000000\n", case)
        self.assertEqual(load["requests"], 2_000_000)
        self.assertEqual(load["rps"], 1_000_000)
        self.assertEqual(load["drained_requests"], 1024)
        self.assertEqual(load["client_cores"], 2.8)
        for raw in ("0 2000000000 200\n", "15 1999999999 200\n", "10 2000000000 0\n",
                    "10 2000000000 200\nextra", "10 2000000000\n"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_throughput(raw, case)


@unittest.skipUnless(sys.platform == "linux" and shutil.which("clang++") and shutil.which("taskset")
                     and set(range(4, 8)) <= os.sched_getaffinity(0), "requires the Linux client CPUs")
class LiveLatencyClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.cases = {case["name"]: case.copy() for case in http.CASES}
        http.prepare(Path(scratch.name), cls.cases.values())

    def exercise(self, case, corrupt=False):
        connections = case["connections"]
        workers = min(4, connections)
        measured = 4
        request = case["request"].read_bytes()
        response = case["response"].read_bytes()
        with ExitStack() as stack:
            listener = stack.enter_context(socket.socket())
            listener.bind(("127.0.0.1", 0))
            listener.settimeout(5)
            listener.listen(connections)
            argv = ["taskset", "-c", "4-7", case["client"], str(listener.getsockname()[1]),
                    str(workers), str(connections), str(measured), case["request"], case["response"],
                    str(http.LATENCY_WARMUPS)]
            proc = stack.enter_context(subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
            peers = [stack.enter_context(listener.accept()[0]) for _ in range(connections)]
            # Withhold responses until every thread has opened its connections.
            tasks = Path(f"/proc/{proc.pid}/task").iterdir()
            masks = [os.sched_getaffinity(int(t.name)) for t in tasks if int(t.name) != proc.pid]
            self.assertCountEqual(masks, [{4 + i} for i in range(workers)])
            for peer in peers:
                peer.settimeout(5)
                peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            for _ in range(1 if corrupt else http.LATENCY_WARMUPS + measured):
                for peer in peers:
                    http.read(peer, request)
                    peer.sendall(b"!" + response[1:] if corrupt else response)
            data, errors = proc.communicate(timeout=8)
            self.assertEqual((proc.returncode, errors), (1 if corrupt else 0, b""))
            self.assertEqual(len(data), 0 if corrupt else 8 * connections * measured)
            self.assertTrue(all(ns > 0 for ns, in struct.iter_unpack("<Q", data)))
            for peer in peers:
                self.assertEqual(peer.recv(1), b"")

    def test_per_socket_warmups_and_per_thread_affinity(self):
        for name in ("http/health/1w", "http/json/4w"):
            with self.subTest(case=name):
                self.exercise(self.cases[name])

    def test_invalid_warmup_fails_without_emitting_samples(self):
        self.exercise(self.cases["http/health/1w"], corrupt=True)


class WrkReceipts(unittest.TestCase):
    raw = """  Latency Distribution
     50%  33.00us
     99%    1.42ms
  24680 requests in 2.00s, 2.41MB read
Requests/sec:  12340.00
Transfer/sec:      1.21MB
"""

    def test_disregard_invalid_pipeline_percentiles(self):
        raw = self.raw.replace("1.42ms", "0.00us")
        self.assertEqual(parse_wrk(raw), dict(requests=24680, rps=12340))

    def test_nearest_rank_from_complete_histograms_only(self):
        # The 99th percentile of 16,384 batches is the 16,221st batch.
        self.assertEqual(percentile([(134, 16220), (280, 1), (341, 163)]), 28)
        for bins in ([], [(40, 16383)], [(0, 16384)], [(51, 0), (70, 16384)],
                     [(40, 16384), (41, 1)], [(100, 10), (90, 16374)]):
            with self.subTest(bins=bins), self.assertRaises(ValueError):
                percentile(bins)

    def test_invalidate_broken_samples(self):
        for raw in (self.raw + "  Socket errors: connect 0, read 1, write 0, timeout 0",
                    self.raw + "  Non-2xx or 3xx responses: 1",
                    self.raw.replace("24680", "0"),
                    self.raw.replace("12340.00", "0.00"), self.raw.replace("12340.00", "1234x")):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_wrk(raw)
