"""Distinguish integrity of transported bytes from reproducibility of their inputs."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from harness import provenance, recount
from harness.report import POLICY
from harness.verify_results import checked_cases, verify_profiles, verify_sample


class Receipts(unittest.TestCase):
    def test_timed_mode_must_match_its_own_positive_check(self):
        original = Path(__file__).resolve().parents[1] / "results/20261224-linux-x86_64-v3/env.json"
        checks = [g for g in json.loads(original.read_bytes())["checks"] if g["workload"] == "btree"]
        cases = [dict(name=f"btree/ycsb10m-{m}", mode=m, paths=["ycsb10m.bin"], slug="btree", cores=1)
                 for m in ("u64", "key16")]
        env = dict(workloads=["btree"], checks=checks, case_order=[c["name"] for c in cases])
        checked_cases(env, cases)
        with self.assertRaisesRegex(ValueError, "independent checks"):
            checked_cases(dict(env, checks=checks[1:]))
        for change in (dict(mode="key16"), dict(paths=["small.bin"]), dict(cores=4)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "invocation"):
                checked_cases(env, [dict(cases[0], **change), cases[1]])

    def test_count_processes_not_threads(self):
        sample = dict(worker_peaks_kib=[123], wall_s=1, user_s=.9, system_s=.1,
                      minor_faults=1, major_faults=0, voluntary_switches=1, involuntary_switches=1)
        verify_sample(dict(sample, case="bfs/rmat20-4t"), 4)
        for case in ("jq/access/name/4t", "http/json/4w"):
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, "measured workers"):
                verify_sample(dict(sample, case=case), 4)
        for metric in ("rps", "p99_us"):
            with self.subTest(metric=metric), self.assertRaisesRegex(ValueError, "HTTP metric"):
                verify_sample(dict(sample, case="bfs/rmat20-4t", **{metric: 100}), 4)
        row = dict(sample, case="http/json/4w", worker_peaks_kib=[123] * 4, worker_cpu_s=[.25] * 4,
                   server_cores=1)
        verify_sample(row, 4)
        with self.assertRaisesRegex(ValueError, "server CPU"):
            verify_sample(dict(row, worker_cpu_s=[1]), 4)
        with self.assertRaisesRegex(ValueError, "server CPU"):
            verify_sample(dict(row, server_cores=4), 4)

    def test_profile_counts_drained_batches_separately_from_throughput(self):
        case = "http/json/4w"
        load = dict(throughput="125000 2000000000 5600000000\n", client_cores=2.8,
                    client_cpu_s=5.6, requests=4_002_048, drained_requests=2048, rps=2_000_000)
        env = dict(perf={"supported": ["instructions"]}, profiles={case: {"cpp": {"instructions": 40}}},
                   accounting={}, comparison=POLICY, profile_loads={case: {"cpp": load}},
                   latency_client={"cases": {case: dict(connections=64, pipeline=32)}})
        verify_profiles(env, ["cpp"])
        for key in ("requests", "drained_requests", "client_cores", "rps"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "profile load"):
                with patch.dict(load, {key: load[key] + 1}):
                    verify_profiles(env, ["cpp"])

    def test_different_committed_source_invalidates_well_formed_run(self):
        pilot = Path(__file__).resolve().parents[1] / "results/20261224-linux-x86_64-v3-m1"
        env = json.loads((pilot / "env.json").read_bytes())
        files = {path: b"changed" for path in env["sources"]}
        with patch.object(provenance, "source_tree", return_value=files):
            with self.assertRaisesRegex(ValueError, "source manifest differs"):
                provenance.check(env)

    def test_counts_require_their_own_load(self):
        name = "http/json/4w"
        profile = {name: {"cpp": {"instructions": 36742}}}
        env = dict(perf={"supported": ["instructions"]}, profiles=profile, accounting={})
        for loads in ({}, {name: {}}, {name: {"cpp": {"requests": 0, "rps": 123}}}):
            with self.subTest(loads=loads), self.assertRaisesRegex(ValueError, "profile load"):
                verify_profiles(dict(env, profile_loads=loads), ["cpp"])
        env["profile_loads"] = {name: {"cpp": {"requests": 100, "rps": 50}}}
        verify_profiles(env, ["cpp"])
        profile[name]["cpp"]["instructions"] = -1
        with self.assertRaisesRegex(ValueError, "counter"):
            verify_profiles(env, ["cpp"])

    def test_unavailable_counters_need_no_load(self):
        env = dict(perf={"supported": []}, profiles={"http/json/4w": {"cpp": None}}, accounting={})
        verify_profiles(env, ["cpp"])

    def test_recount_requires_identical_artifacts_and_complete_ranges(self):
        run = Path(__file__).resolve().parents[1] / "results/20261224-linux-x86_64-v3-m4"
        original = (run / "env.json").read_bytes()
        env = json.loads(original)
        report = json.loads((run / "disassembly.json").read_bytes())
        recount.verify(report, env, original)
        rust = report["builds"]["rust"]
        changed = dict(rust, rebuilt_sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "identical executable"):
            recount.verify(dict(report, builds=dict(report["builds"], rust=changed)), env, original)
        rust["collisions"].popitem()
        with self.assertRaisesRegex(ValueError, "totals disagree"):
            recount.verify(report, env, original)
