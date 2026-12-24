import json
from collections import Counter
import unittest

from harness.export import rotations
from harness.report import bfs_costs, bfs_schedule, compare, markdown, orders, summarize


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


class PairedMeasurements(unittest.TestCase):
    names = ["blood", "cpp", "rust", "zig-fast", "zig-safe"]

    def test_positions_and_predecessors_are_balanced(self):
        schedule = list(orders(self.names, 10, paired=True))
        first, second = schedule[:5], schedule[5:]
        for cycle in (first, second):
            for position in zip(*cycle):
                self.assertCountEqual(position, self.names)
        transitions = Counter(pair for row in first + second for pair in zip(row, row[1:]))
        self.assertEqual(len(transitions), 20)
        self.assertEqual(set(transitions.values()), {2})

    def test_median_cliff_is_flagged_even_when_paired_ratios_are_stable(self):
        # A one-round shift in a shared slowdown puts the two medians on
        # opposite sides of the cliff. The paired ratio is still 2x.
        rows = []
        for i, order in enumerate(orders(self.names, 25, paired=True)):
            for pos, variant in enumerate(order):
                wall = (2 if i < 13 else 4) if variant == "cpp" else (1 if i < 12 else 2)
                rows.append(dict(case="test", variant=variant, position=pos, round=i, wall_s=wall))
        result = summarize(rows, ["test"], self.names, 25, paired=True)
        scores = result["results"]["test"]["variants"]["blood"]
        self.assertEqual(result["count"], 125)
        self.assertEqual(scores["ratio_of_medians"], 1)
        self.assertEqual(scores["paired"]["median"], 2)
        self.assertCountEqual(scores["flags"], ["split", "drift"])
        self.assertIsNone(scores["speedup"])
        for row in rotations(result, rows):
            if row["variant"] == "blood":
                self.assertIsNone(row["speedup_vs_cpp"])
                self.assertIn("split", row["flags"])

    def test_unstable_reference_affects_every_candidate(self):
        rows = [dict(case="test", variant=v, position=j, round=i, wall_s=1,
                     probe_ns=1300 if v == "cpp" and i < 6 else 1000)
                for i, order in enumerate(orders(self.names, 25, paired=True))
                for j, v in enumerate(order)]
        scores = summarize(rows, ["test"], self.names, 25, paired=True)["results"]["test"]
        self.assertTrue(all(s["flags"] == ["probe"] for s in scores["variants"].values()))

    def test_exact_ten_percent_spread_is_flagged(self):
        reference = [dict(wall_s=v) for v in [90] * 5 + [94, 97] + [100] * 8]
        result = compare([dict(wall_s=100)] * 15, reference, "wall_s")
        self.assertEqual(result["flags"], ["spread"])

    def test_throughput_direction_and_client_saturation(self):
        case = "http/json/4w"
        rows = [dict(case=case, variant=v, position=j, round=i,
                     rps=200 if v == "rust" else 100, client_cores=3.9 if v == "blood" else 2,
                     server_cores=3.6 if v == "zig-fast" else 3.8)
                for i, order in enumerate(orders(self.names, 15, paired=True))
                for j, v in enumerate(order)]
        variants = summarize(rows, [case], self.names, 15, paired=True)["results"][case]["variants"]
        self.assertEqual(variants["rust"]["speedup"], 2)
        self.assertIsNone(variants["blood"]["speedup"])
        self.assertEqual(variants["blood"]["flags"], ["client"])
        self.assertEqual(variants["zig-fast"]["flags"], ["load"])
        self.assertIsNone(variants["zig-fast"]["speedup"])

    def test_bfs_setup_does_not_enter_incremental_cost(self):
        times = {"decode": .125, "1t": .205, "1tx8": .765, "4t": .145, "4tx8": .285}
        rows = [dict(variant=v, round=i, measurements=[dict(mode=m, wall_s=times[m]) for m in modes])
                for i, v, modes in bfs_schedule(self.names)]
        self.assertEqual(bfs_costs(rows, self.names)["cpp"], {"decode": 125, "1t": 80, "4t": 20})
        with self.assertRaises(ValueError):
            bfs_costs(rows[:-1], self.names)
