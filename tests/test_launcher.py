"""Run the actual shell launcher while a different checkout replaces its files."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class PinnedReplay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.scratch = self.root / "scratch space"
        self.scratch.mkdir()
        harness = self.root / "harness"
        harness.mkdir()
        self.launcher = harness / "sandbox_run.sh"
        shutil.copy2(Path(__file__).resolve().parents[1] / "harness/sandbox_run.sh", self.launcher)
        (harness / "verify_results.py").write_text("""\
from pathlib import Path
import sys
output, flag, revision, count, rounds = sys.argv[1:]
assert (flag, count) == ("--revision", "--rounds")
if Path(output, "record").read_text() != revision + ":" + rounds:
    sys.exit(31)
print("replayed", revision)
""")
        adapter = self.root / "adapter"
        adapter.write_text("""\
#!/usr/bin/env python3
import os
from pathlib import Path
import sys
repo, revision, output, rounds, case = sys.argv[1:]
assert case == "zlib"
harness = Path(repo) / "harness"
(harness / "sandbox_run.sh").write_text("exit 72\\n" * 1000)
(harness / "verify_results.py").write_text("raise SystemExit(73)")
if os.environ["MODE"] == "fail":
    sys.exit(23)
Path(output).mkdir()
value = revision if os.environ["MODE"] == "ok" else "different"
Path(output, "record").write_text(value + ":" + rounds)
""")
        adapter.chmod(0o755)
        self.env = dict(os.environ, TMPDIR=str(self.scratch), LANGBENCH_ADAPTER=str(adapter))
        self.env.pop("LANGBENCH_REVISION", None)
        for args in (["init", "-q"], ["add", "harness"],
                     ["-c", "user.name=Test", "-c", "user.email=test@example.org",
                      "-c", "commit.gpgSign=false", "commit", "-qm", "test"]):
            subprocess.run(["git", *args], cwd=self.root, check=True)
        self.revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.root, text=True).strip()

    def launch(self, mode):
        proc = subprocess.run(["bash", str(self.launcher), "output dir", "15", "zlib"],
                              cwd=self.root, env=dict(self.env, MODE=mode), capture_output=True, text=True)
        self.assertEqual(list(self.scratch.iterdir()), [])
        return proc

    def test_checkout_change_during_collection(self):
        proc = self.launch("ok")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "replayed " + self.revision)

    def test_adapter_failure_is_not_hidden(self):
        self.assertEqual(self.launch("fail").returncode, 23)

    def test_mismatched_receipt_fails_after_checkout_change(self):
        self.assertEqual(self.launch("corrupt").returncode, 31)

    def test_older_revision_uses_its_own_verifier(self):
        (self.root / "harness/verify_results.py").write_text("raise SystemExit(99)")
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                        "-c", "commit.gpgSign=false", "commit", "-qam", "different verifier"],
                       cwd=self.root, check=True)
        self.env["LANGBENCH_REVISION"] = self.revision
        proc = self.launch("ok")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "replayed " + self.revision)
