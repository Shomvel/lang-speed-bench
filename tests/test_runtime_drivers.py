"""Exercise real driver dispatch, worker shutdown and pipe backpressure."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from harness import build


class RuntimeDrivers(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node") or shutil.which("bun"), "requires Node.js or Bun")
    def test_parallel_bfs_drains_large_output_after_worker_exit(self):
        # A path has one vertex per level. The eight-pass output exceeds
        # 64 KiB even though the graph is small.
        n = 2100
        arcs, offsets = [], [0]
        for i in range(n):
            if i:
                arcs.append(i - 1)
            if i + 1 < n:
                arcs.append(i + 1)
            offsets.append(len(arcs))
        words = [n, len(arcs), 1, 0, *offsets, *arcs]
        data = b"BFS1" + struct.pack(f"<{len(words)}I", *words)
        expected = (struct.pack("<III", 0, 0, n) + struct.pack("<I", 1) * n) * 8

        for name, tool in [("js", "node"), ("js-bun", "bun"), ("js-bun-aot", "bun")]:
            if not shutil.which(tool):
                continue
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                plugin, _ = build.plugins(runtimes=True)[name]
                plan = plugin.prepare(work, {"bfs": build.ROOT / "workloads/atomic/bfs"}, name)
                for cmd in plan["clean"]:
                    subprocess.run(cmd, cwd=work, capture_output=True, check=True, timeout=60)
                driver = build.application(work, work / plan["binary"], plan)
                if name == "js-bun-aot":
                    shutil.rmtree(work / "bfs")
                (work / "path.csr").write_bytes(data)
                job = subprocess.run([driver, "bfs", "4tx8", "path.csr"], cwd=work,
                                     capture_output=True, timeout=30)
                self.assertEqual((job.returncode, job.stderr), (0, b""))
                self.assertEqual(job.stdout, expected)
