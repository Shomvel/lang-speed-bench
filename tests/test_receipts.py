"""Distinguish integrity of transported bytes from reproducibility of their inputs."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from harness import provenance, recount
from harness.verify_results import verify_profiles


class Receipts(unittest.TestCase):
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
