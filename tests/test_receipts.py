"""Distinguish integrity of transported bytes from reproducibility of their inputs."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from harness import provenance, recount
from harness.report import POLICY, RUNTIME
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
        row = dict(sample, case="http/json/4w", wall_s=2, worker_peaks_kib=[123] * 4,
                   worker_cpu_s=[.25] * 4, server_cores=.5)
        verify_sample(row, 4)
        with self.assertRaisesRegex(ValueError, "server CPU"):
            verify_sample(dict(row, worker_cpu_s=[1]), 4)
        with self.assertRaisesRegex(ValueError, "server CPU"):
            verify_sample(dict(row, server_cores=4), 4)

    def test_http_server_load_cannot_use_less_than_the_client_window(self):
        sample = dict(case="http/json/4w", worker_peaks_kib=[123] * 4,
                      user_s=6.4, system_s=1, worker_cpu_s=[1.85] * 4,
                      minor_faults=1, major_faults=0, voluntary_switches=1, involuntary_switches=1)
        # 7.4 CPU seconds would cross the 3.8-core load cutoff with a 1.9s denominator.
        for elapsed in (2, 2.01):
            verify_sample(dict(sample, wall_s=elapsed, server_cores=7.4 / elapsed), 4)
        for elapsed in (1.9, 1.999999999):
            with self.subTest(elapsed=elapsed), self.assertRaisesRegex(ValueError, "throughput window"):
                verify_sample(dict(sample, wall_s=elapsed, server_cores=7.4 / elapsed), 4)

    def test_runtime_load_excludes_server_setup_and_teardown(self):
        row = dict(case="http/json/1w", worker_peaks_kib=[123], wall_s=2.01, user_s=1.9,
                   system_s=.3, worker_cpu_s=[2.2], server_cores=.85, server_window_ns=1_700_000_000,
                   probe_ns=1000, probe_cpus_ns={"2": 1000},
                   minor_faults=1, major_faults=0, voluntary_switches=1, involuntary_switches=1)
        verify_sample(row, 1, RUNTIME)
        for change in [dict(server_cores=2.2 / 2.01), dict(server_window_ns=None),
                       dict(server_window_ns=2_200_000_000, server_cores=1.1),
                       dict(worker_cpu_s=[1.3], user_s=1.0)]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "server CPU"):
                verify_sample(dict(row, **change), 1, RUNTIME)

    def test_v1_only_serial_file_samples_have_a_speed_sentinel(self):
        sample = dict(worker_peaks_kib=[123], wall_s=2, user_s=1, system_s=1,
                      minor_faults=1, major_faults=0, voluntary_switches=1, involuntary_switches=1)
        serial = dict(sample, case="bfs/rmat20-1t")
        verify_sample(dict(serial, probe_ns=1000), 1)
        with self.assertRaisesRegex(ValueError, "missing serial"):
            verify_sample(serial, 1)
        threaded = dict(sample, case="bfs/rmat20-4t")
        http = dict(sample, case="http/health/1w", worker_cpu_s=[2], server_cores=1)
        for row, cores in [(threaded, 4), (http, 1)]:
            verify_sample(row, cores)
            with self.subTest(case=row["case"]), self.assertRaisesRegex(ValueError, "unexpected serial"):
                verify_sample(dict(row, probe_ns=1000), cores)

    def test_probe_identity_and_median_for_every_worker_cpu(self):
        base = dict(worker_peaks_kib=[123], wall_s=2, user_s=1, system_s=0, minor_faults=1,
                    major_faults=0, voluntary_switches=0, involuntary_switches=0)
        for case, n in (("bfs/rmat20-4t", 4), ("jq/access/name/4t", 4), ("http/health/1w", 1),
                        ("http/json/4w", 4), ("zlib/silesia", 1)):
            sample = dict(base, case=case, probe_ns=1000, probe_cpus_ns=dict.fromkeys("0123" if n == 4 else "2", 1000))
            if not case.startswith("bfs/"):
                sample.update(worker_peaks_kib=[123] * n)
            if case.startswith("http/"):
                sample.update(worker_cpu_s=[1/n] * n, server_cores=.5)
            verify_sample(sample, n, POLICY)
            for change in (dict(probe_ns=999), dict(probe_cpus_ns={}), dict(probe_cpus_ns={"0": 1000}),
                           dict(probe_cpus_ns=dict.fromkeys(sample["probe_cpus_ns"], True))):
                with self.subTest(case=case, change=change), self.assertRaisesRegex(ValueError, "sentinel"):
                    verify_sample(dict(sample, **change), n, POLICY)

    def test_booleans_cannot_replace_matching_cpu_or_counter_values(self):
        sample = dict(case="http/health/1w", worker_peaks_kib=[123], wall_s=2, user_s=1,
                      system_s=1, worker_cpu_s=[2], server_cores=1,
                      minor_faults=1, major_faults=0, voluntary_switches=1, involuntary_switches=1)
        for key, value in [("user_s", True), ("major_faults", False), ("server_cores", True)]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "accounting"):
                verify_sample(dict(sample, **{key: value}), 1)
        with self.assertRaisesRegex(ValueError, "server CPU"):
            verify_sample(dict(sample, worker_cpu_s=[True], system_s=0, server_cores=.5), 1)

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

    def test_health_profile_requires_one_real_drained_request(self):
        case = "http/health/1w"
        load = dict(throughput="100000 2000000000 1000000000\n", client_cores=.5,
                    client_cpu_s=1, requests=100_001, drained_requests=1, rps=50_000)
        env = dict(perf={"supported": ["instructions"]}, profiles={case: {"cpp": {"instructions": 40}}},
                   accounting={}, comparison=POLICY, profile_loads={case: {"cpp": load}},
                   latency_client={"cases": {case: dict(connections=1, pipeline=1)}})
        verify_profiles(env, ["cpp"])
        for key in ("drained_requests", "client_cpu_s"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "profile load"):
                with patch.dict(load, {key: True}):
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
