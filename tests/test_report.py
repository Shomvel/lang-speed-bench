import json
import unittest

from harness.report import markdown, orders, summarize


class Replay(unittest.TestCase):
    def setUp(self):
        self.names = ["cpp", "zig-fast", "zig-safe"]
        self.samples = [dict(case="inflate", round=i, position=pos, variant=name, wall_s=t)
                        for i, order in enumerate(orders(self.names, 3))
                        for pos, (name, t) in enumerate(zip(order, (1, 1, 100)))]

    def test_preserve_columns_and_outliers(self):
        env = {"revision": "example", "builds": {}, "columns": self.names[::-1]}
        for name in self.names:
            env["builds"][name] = dict(safety="safe", clean_s=1, incremental_s=1, stripped_bytes=1, text_bytes=1)
        result = summarize(self.samples, ["inflate"], self.names, 3)
        replay = markdown(result, json.loads(json.dumps(env, sort_keys=True)))
        self.assertLess(replay.index("zig-safe"), replay.index("zig-fast"))
        self.assertEqual(result["results"]["inflate"]["variants"]["cpp"]["wall_s"]["max"], 100)

    def test_reject_bad_schedule(self):
        for bad in [self.samples[:-1], self.samples[::-1], self.samples + self.samples[:1]]:
            with self.assertRaises(ValueError):
                summarize(bad, ["inflate"], self.names, 3)
