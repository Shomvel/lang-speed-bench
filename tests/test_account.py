import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from collections import Counter

from harness import measure, report


class Diagnostics(unittest.TestCase):
    def test_every_bfs_mode_is_warm_before_recording_probes(self):
        bins = dict.fromkeys(["blood", "cpp", "rust", "zig-fast", "zig-safe"])
        cases = [dict(mode=mode) for mode in ("decode", "1t", "1tx8", "4t", "4tx8")]
        calls = Counter()

        def run(name, case):
            key = name, case["mode"]
            calls[key] += 1
            return dict(wall_s=calls[key])

        def probe(case):
            self.assertEqual(len(calls), 25)
            self.assertGreaterEqual(min(calls.values()), 2)
            return dict(probe_ns=1000, probe_cpus_ns={"2": 1000})

        with patch.object(measure, "sample", run), patch.object(measure, "probes", probe):
            rows = measure.bfs_diagnostics({name: name for name in bins}, cases)
        observations = report.bfs_series(rows, sorted(bins), report.BFS_ROUNDS)
        for modes in observations.values():
            for series in modes.values():
                self.assertEqual([m["wall_s"] for m in series], list(range(3, report.BFS_ROUNDS + 3)))
                self.assertTrue(all(m["probe_ns"] == 1000 for m in series))


@unittest.skipUnless(sys.platform == "linux" and shutil.which("clang") and shutil.which("taskset")
                     and set(range(8)) <= os.sched_getaffinity(0), "requires the Linux benchmark host")
class Accounting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.probe = cls.root / "probe"
        cls.probe.write_text("""#!/usr/bin/python3
from pathlib import Path
import sys, os
_, slug, mode, *files = sys.argv
assert slug == 'probe'
if mode == 'fail':
    sys.exit(23)
if mode == 'stderr':
    print('unexpected diagnostic', file=sys.stderr)
assert os.getenv('BLOOD_THREADS') == ('4' if mode == 'threads' else '1')
mask = os.sched_getaffinity(0)
if mode == 'shards':
    assert len(files) == 1 and mask == {int(files[0])}
    Path(files[0]).touch(exist_ok=False)
else:
    assert files == ['first', 'second']
    assert mask == (set(range(4)) if mode == 'threads' else {2})
print('stdout from contender')
""")
        cls.probe.chmod(0o755)
        cls.base = dict(slug="probe", paths=[cls.root / name for name in ("first", "second")])
        measure.prepare(cls.root, [cls.base])

    def check_placement(self, dev):
        for mode in ["serial", "threads", "shards"]:
            case = dict(self.base, mode=mode, cores=1 if mode == "serial" else 4)
            if mode == "shards":
                case["shards"] = [self.root / str(i) for i in range(4)]
            row = measure.sample(self.probe, case, dev=dev)
            self.assertEqual(len(row["worker_peaks_kib"]), 4 if mode == "shards" else 1)
            self.assertGreater(row["peak_rss_kib"], 0)
        self.assertTrue(all(f.is_file() for f in case["shards"]))
        for p in case["shards"]:
            p.unlink()

    def test_file_order_sharding_and_affinity(self):
        for dev in (False, True):
            with self.subTest(dev=dev):
                self.check_placement(dev)

    def test_fixed_work_probe_runs_separately(self):
        for cores, cpus in [(1, {"2"}), (4, set("0123"))]:
            result = measure.probes(dict(self.base, cores=cores))
            self.assertEqual(set(result["probe_cpus_ns"]), cpus)
            self.assertGreater(min(result["probe_cpus_ns"].values()), 0)

    def test_never_accept_failed_children(self):
        for mode in ["stderr", "fail"]:
            with self.subTest(mode=mode), self.assertRaises(RuntimeError):
                measure.sample(self.probe, dict(self.base, mode=mode, cores=1))
