import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from harness import measure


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

    def test_file_order_sharding_and_affinity(self):
        for mode in ["serial", "threads", "shards"]:
            case = dict(self.base, mode=mode, cores=1 if mode == "serial" else 4)
            if mode == "shards":
                case["shards"] = [self.root / str(i) for i in range(4)]
            row = measure.sample(self.probe, case)
            self.assertEqual(len(row["worker_peaks_kib"]), 4 if mode == "shards" else 1)
            self.assertGreater(row["peak_rss_kib"], 0)
        self.assertTrue(all(f.is_file() for f in case["shards"]))

    def test_fixed_work_probe_runs_separately(self):
        self.assertGreater(measure.probe(self.base["account"]), 0)

    def test_never_accept_failed_children(self):
        for mode in ["stderr", "fail"]:
            with self.subTest(mode=mode), self.assertRaises(RuntimeError):
                measure.sample(self.probe, dict(self.base, mode=mode, cores=1))
