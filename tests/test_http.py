import unittest

from harness.oracles.http import parse_wrk, percentile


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
