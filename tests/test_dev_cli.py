import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import cli, measure, report, run_all, verify_results

ROOT = Path(__file__).resolve().parents[1]
PAIRED_V2 = ROOT / "results" / "20261224-linux-x86_64-v3-paired-v2"
PAIRED_V3 = ROOT / "results" / "20261225-linux-x86_64-v3-paired-v3"
PAIRED_V4 = ROOT / "results" / "20261225-linux-x86_64-v3-paired-v4"


class DevModeAndCli(unittest.TestCase):
    def test_dev_receipt_is_rejected_by_published_verifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            files = {
                "env.json": json.dumps({"mode": "dev", "comparison": "dev", "revision": "deadbeef"}).encode(),
                "samples.jsonl": b"",
                "summary.json": b"{}",
                "report.md": b"# dev\n",
            }
            for name, blob in files.items():
                (d / name).write_bytes(blob)
            manifest = "".join(f"{hashlib.sha256(blob).hexdigest()}  {name}\n"
                               for name, blob in files.items())
            (d / "SHA256SUMS").write_text(manifest)
            with self.assertRaisesRegex(ValueError, "dev receipts"):
                verify_results.verify(d)

    def test_dev_flags_require_dev_mode(self):
        args = SimpleNamespace(
            dev=False, variants=["cpp"], cases=[], skip_checks=False,
            warmups=None, with_perf=False, out=Path("/tmp/unused"),
            revision="abc", rounds=25, workloads=["mini-wasm"],
        )
        with self.assertRaisesRegex(ValueError, "require --dev"):
            run_all.execute(args)

    def test_dev_orders_and_summary_support_arbitrary_subset_and_rounds(self):
        names = ["rust", "blood"]
        schedule = list(report.dev_orders(names, 3))
        self.assertEqual(schedule, [["rust", "blood"], ["blood", "rust"], ["blood", "rust"]])
        samples = []
        for i, order in enumerate(schedule):
            for pos, name in enumerate(order):
                samples.append(dict(
                    case="mini-wasm/coremark", variant=name, round=i, position=pos,
                    wall_s=0.08 if name == "rust" else 0.10,
                    user_s=0.08, system_s=0.0, peak_rss_kib=2400,
                ))
        summary = report.summarize_dev(samples, ["mini-wasm/coremark"], names, 3)
        self.assertEqual(summary["mode"], "dev")
        self.assertEqual(summary["reference"], "rust")
        self.assertAlmostEqual(summary["results"]["mini-wasm/coremark"]["variants"]["rust"]["speedup"], 1.0)
        self.assertAlmostEqual(summary["results"]["mini-wasm/coremark"]["variants"]["blood"]["speedup"], 0.8)
        env = dict(
            revision="abc1234-dirty", warmups=0, columns=names,
            builds={
                "rust": dict(safety="safe", clean_s=5.0, stripped_bytes=500000, text_bytes=400000),
                "blood": dict(safety="safe", clean_s=3.0, stripped_bytes=600000, text_bytes=500000),
            },
        )
        md = report.markdown_dev(summary, env)
        self.assertIn("[DEV — NOT FOR PUBLICATION]", md)
        self.assertIn("0.80×", md)

    def test_dev_cpu_mapping_wraps_small_hosts_without_touching_strict_mode(self):
        with patch.object(measure, "available_cpus", return_value=[0, 1]):
            self.assertEqual(measure.map_cpus([2], dev=False), [2])
            self.assertEqual(measure.map_cpus([2], dev=True), [0])
            self.assertEqual(measure.map_cpus([0, 1, 2, 3], dev=True), [0, 1, 0, 1])
            case = dict(slug="bfs", mode="4t", paths=[Path("/tmp/rmat20.csr")], cores=4)
            strict_cmd = measure.processes_for(Path("/tmp/bench"), case, dev=False)[0]
            dev_cmd = measure.processes_for(Path("/tmp/bench"), case, dev=True)[0]
            self.assertEqual(strict_cmd[:3], ["taskset", "-c", "0-3"])
            self.assertEqual(dev_cmd[:3], ["taskset", "-c", "0,1"])

    def test_balanced_workload_summary_matches_paired_v2(self):
        env, summary = verify_results.verify(PAIRED_V2, git=False)
        rows = report.workload_summary(summary, env["columns"])
        self.assertEqual([r["workload"] for r in rows], list(run_all.DEFAULT))
        jq = next(r for r in rows if r["workload"] == "jq")
        self.assertEqual(jq["total_cases"], 17)
        self.assertEqual(jq["variants"]["rust"]["scored"], 11)
        self.assertEqual(jq["variants"]["rust"]["flagged"], 6)
        http = next(r for r in rows if r["workload"] == "http")
        self.assertIsNone(http["variants"]["cpp"]["geomean"])

    def test_cli_summary_json_and_recipe_digest(self):
        self.assertEqual(len(cli.recipe_sha256()), 64)
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            cli.main(["summary", str(PAIRED_V2), "--json"])
        payload = json.loads(buf.getvalue())
        self.assertEqual(len(payload), 10)

    def test_balanced_workload_summary_matches_paired_v3(self):
        env, summary = verify_results.verify(PAIRED_V3, git=False)
        rows = report.workload_summary(summary, env["columns"])
        self.assertEqual([r["workload"] for r in rows], list(run_all.DEFAULT))
        for r in rows:
            self.assertIsNotNone(r["variants"]["cpp"]["geomean"], r["workload"])

    def test_balanced_workload_summary_matches_paired_v4(self):
        env, summary = verify_results.verify(PAIRED_V4, git=False)
        rows = report.workload_summary(summary, env["columns"])
        self.assertEqual([r["workload"] for r in rows], list(run_all.DEFAULT))
        for r in rows:
            for name in env["columns"]:
                self.assertIsNotNone(r["variants"][name]["geomean"], (r["workload"], name))
                self.assertEqual(r["variants"][name]["flagged"], 0, (r["workload"], name))

    def test_charts_match_verified_paired_v4_receipt(self):
        from harness import charts
        checked = charts.render_all(PAIRED_V4, ROOT / "charts", check=True)
        self.assertEqual([p.name for p in checked], ["speed.svg", "builds.svg", "memory.svg"])


if __name__ == "__main__":
    unittest.main()
