import json
from collections import Counter
from pathlib import Path
import unittest

from harness.export import rotations
from harness.runtime_contract import RUNTIMES
from harness.report import (BFS_ROUNDS, POLICY, V1, bfs_costs, bfs_schedule, bfs_summary,
                            compare, markdown, orders, summarize, variable, workload_summary)


class Replay(unittest.TestCase):
    def test_runtime_summary_uses_identical_case_sets_or_withholds(self):
        def case(go, js):
            return {"variants": {"cpp": {"speedup": 1}, "go": {"speedup": go},
                                 "js": {"speedup": js}}}

        data = {"results": {"jq/a": case(None, 2), "jq/b": case(3, None),
                            "bfs/1t": case(2, 1), "bfs/4t": case(4, None)}}
        jq, bfs = workload_summary(data, ["cpp", "go", "js"], common=True)
        self.assertEqual(jq["common_cases"], [])
        self.assertTrue(all(v["geomean"] is None for v in jq["variants"].values()))
        self.assertEqual(bfs["common_cases"], ["bfs/1t"])
        self.assertEqual(bfs["variants"]["go"]["geomean"], 2)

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

    def test_ten_build_positions_neighbors_and_bfs_modes_are_balanced(self):
        names = sorted([*self.names, *RUNTIMES])
        for cycles in (3, 5):
            schedule = list(orders(names, cycles * len(names), paired=True))
            positions = Counter((name, i) for row in schedule for i, name in enumerate(row))
            neighbors = Counter(pair for row in schedule for pair in zip(row, row[1:]))
            self.assertEqual((len(positions), set(positions.values())), (100, {cycles}))
            self.assertEqual((len(neighbors), set(neighbors.values())), (90, {cycles}))
        modes = Counter((name, i, mode) for _, name, row in bfs_schedule(names, 30)
                        for i, mode in enumerate(row))
        self.assertEqual((len(modes), set(modes.values())), (250, {6}))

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
        result = summarize(rows, ["test"], self.names, 25, policy=V1)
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
        scores = summarize(rows, ["test"], self.names, 25, policy=V1)["results"]["test"]
        self.assertTrue(all(s["flags"] == ["probe"] for s in scores["variants"].values()))

    def test_exact_ten_percent_spread_is_flagged(self):
        reference = [dict(wall_s=v) for v in [90] * 5 + [94, 97] + [100] * 8]
        result = compare([dict(wall_s=100)] * 15, reference, "wall_s", policy=V1)
        self.assertEqual(result["flags"], ["spread"])

    def test_throughput_direction_and_client_saturation(self):
        case = "http/json/4w"
        rows = [dict(case=case, variant=v, position=j, round=i,
                     rps=200 if v == "rust" else 100, client_cores=3.9 if v == "blood" else 2,
                     server_cores=3.6 if v == "zig-fast" else 3.8)
                for i, order in enumerate(orders(self.names, 15, paired=True))
                for j, v in enumerate(order)]
        variants = summarize(rows, [case], self.names, 15, policy=V1)["results"][case]["variants"]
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

    def test_gradual_change_in_the_published_silesia_run(self):
        path = Path(__file__).resolve().parents[1] / "results/20261224-linux-x86_64-v3-paired-v1/samples.jsonl"
        rows = [r for line in path.read_bytes().splitlines() if (r := json.loads(line))["case"] == "zlib/silesia"]
        sides = [[dict(r, probe_cpus_ns={"2": r["probe_ns"]}) for r in rows if r["variant"] == name]
                 for name in ("zig-fast", "cpp")]
        self.assertEqual(compare(*sides, "wall_s", policy=V1)["flags"], [])
        self.assertEqual(compare(*sides, "wall_s")["flags"], ["probe"])

    def test_gradual_probe_variation_and_isolated_outliers(self):
        self.assertTrue(variable(list(range(95, 106))))  # IQR / median = 5%
        self.assertTrue(variable([100] * 5 + [104] * 11 + [108] * 5))  # P80 / P20 = 1.08
        self.assertFalse(variable([100] * 24 + [200]))

    def test_one_bad_cpu_and_unstable_tail_even_with_flat_rps(self):
        rows = [dict(case="http/health/4w", rps=800, p99_us=500, probe_ns=1000,
                     probe_cpus_ns=dict.fromkeys("0123", 1000)) for _ in range(25)]
        baseline = [dict(r, p99_us=300 + 12*i, probe_cpus_ns={**r["probe_cpus_ns"], "3": 1000 + 8*i})
                    for i, r in enumerate(rows)]
        self.assertCountEqual(compare(rows, baseline, "rps")["flags"], ["probe", "tail"])

    def test_short_process_is_measured_but_not_ranked(self):
        rows = [dict(case="sat", variant=v, round=i, position=j, wall_s=.003, probe_cpus_ns={"2": 1000})
                for i, order in enumerate(orders(self.names, 15, paired=True)) for j, v in enumerate(order)]
        result = summarize(rows, ["sat"], self.names, 15, policy=POLICY)
        for row in rotations(result, rows):
            self.assertEqual(row["flags"], "startup")
            self.assertIsNone(row["speedup_vs_cpp"])

    def test_bfs_diagnostics_detect_cross_block_drift_and_variable_probes(self):
        times = {"decode": .22, "1t": .24, "1tx8": .8, "4t": .15, "4tx8": .29}
        rows = [dict(variant=v, round=i, measurements=[
            dict(mode=m, wall_s=times[m], probe_cpus_ns={"2": 1000 + (i*15 if m == "4tx8" else 0)})
            for m in modes]) for i, v, modes in bfs_schedule(self.names, BFS_ROUNDS)]
        results = {"bfs/rmat20-" + mode: dict(variants={v: dict(wall_s=dict(median=t)) for v in self.names})
                   for mode, t in [("1t", .2), ("4t", .15)]}
        data = bfs_summary(rows, self.names, dict(results=results))["cpp"]
        self.assertEqual(data["decode"]["flags"], ["drift"])
        self.assertEqual(data["1t"]["flags"], ["drift"])
        self.assertEqual(data["4t"]["flags"], ["probe"])
        self.assertAlmostEqual(data["4t"]["median_ms"], 20)
        with self.assertRaises(ValueError):
            bfs_summary(rows[:-1], self.names, dict(results=results))
