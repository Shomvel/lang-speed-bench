import unittest

from harness.oracles.http import parse_wrk


class WrkReceipts(unittest.TestCase):
    raw = """  Latency Distribution
     50%  33.00us
     99%    1.42ms
  24680 requests in 2.00s, 2.41MB read
Requests/sec:  12340.00
Transfer/sec:      1.21MB
"""

    def test_latency_units(self):
        for value, expected in [("1.42ms", 1420), ("840us", 840), ("1.12s", 1120000)]:
            parsed = parse_wrk(self.raw.replace("1.42ms", value))
            self.assertEqual(parsed, dict(requests=24680, rps=12340, p99_us=expected))

    def test_invalidate_broken_samples(self):
        for raw in (self.raw + "  Socket errors: connect 0, read 1, write 0, timeout 0",
                    self.raw + "  Non-2xx or 3xx responses: 1",
                    self.raw.replace("99%", "98%"), self.raw.replace("24680", "0"),
                    self.raw.replace("12340.00", "0.00"), self.raw.replace("12340.00", "1234x")):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_wrk(raw)
