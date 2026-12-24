from pathlib import Path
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
