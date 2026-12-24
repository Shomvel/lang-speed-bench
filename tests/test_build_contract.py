"""Check paired receipts against real plugin plans without invoking a compiler."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from harness import build
from harness.build_contract import checked_plans


def receipt(workloads):
    # Borrow actual Linux loader output, not the historical compiler flags.
    run = build.ROOT / "results/20261224-linux-x86_64-v3/env.json"
    builds = json.loads(run.read_bytes())["builds"]
    paths = {slug: next((build.ROOT / "workloads").glob("*/" + slug)) for slug in workloads}
    sources = {str(p.relative_to(build.ROOT)): build.digest(p)
               for root in [build.HERE / "plugins", *paths.values()]
               for p in root.rglob("*") if p.is_file()}
    with tempfile.TemporaryDirectory() as scratch:
        for name, (plugin, safety) in build.plugins().items():
            work = Path(scratch) / "build" / name
            work.mkdir(parents=True)
            builds[name].update(safety=safety, plan=plugin.prepare(work, paths, name))
    # The JSON round trip also removes aliases between clean and rebuild argv.
    return json.loads(json.dumps(dict(builds=builds, workloads=workloads, sources=sources)))


class BuildContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = receipt(["mini-wasm", "http", "jq"])

    def test_only_transient_paths_and_load_addresses_are_ignored(self):
        original = copy.deepcopy(self.env)
        expected = checked_plans(self.env)
        self.assertEqual(original, self.env)
        moved = original["builds"]
        for cmd in moved["cpp"]["plan"]["clean"][:-2]:
            cmd[-3] = cmd[-3].replace(str(build.ROOT), "/workspace")
        for name in ("zig-safe", "zig-fast"):
            moved[name]["plan"]["env"]["ZIG_GLOBAL_CACHE_DIR"] = f"/tmp/second/build/{name}/global-cache"
        moved["rust"]["ldd"][0] = "linux-vdso.so.1 (0xabc)"
        self.assertEqual(expected, checked_plans(original))
        moved["cpp"]["plan"]["clean"][0][-3] = "/elsewhere/" + moved["cpp"]["plan"]["clean"][0][-3][1:]
        with self.assertRaises(ValueError):
            checked_plans(original)

    def test_non_http_subset_uses_rustc_and_permits_unused_libraries_to_drop(self):
        env = receipt(["raster2d"])
        cpp = env["builds"]["cpp"]
        cpp["ldd"] = [line for line in cpp["ldd"] if "libc.so.6" in line]
        checked_plans(env)
        env["builds"]["rust"]["plan"]["incremental"][0].remove("-Clto=thin")
        with self.assertRaisesRegex(ValueError, "rust"):
            checked_plans(env)

    def test_unaligned_flags_and_driver(self):
        for name, change in [
            ("cpp", lambda p: p["clean"][1].remove("-fno-math-errno")),
            ("cpp", lambda p: p["incremental"][-1].append("-fprofile-use=data")),
            ("rust", lambda p: p["env"].update(RUSTFLAGS="-Ctarget-cpu=native")),
            ("blood", lambda p: p["env"].clear()),
            ("zig-safe", lambda p: p["incremental"][0].append("-Doptimize=ReleaseFast")),
            ("zig-fast", lambda p: p["env"].update(ZIG_GLOBAL_CACHE_DIR="/tmp/build/zig-safe/global-cache")),
        ]:
            env = copy.deepcopy(self.env)
            change(env["builds"][name]["plan"])
            with self.subTest(variant=name), self.assertRaisesRegex(ValueError, name):
                checked_plans(env)
        for source in ("harness/plugins/driver.rs.in", "workloads/atomic/http/rust/Cargo.toml"):
            env = copy.deepcopy(self.env)
            env["sources"][source] = "0" * 64
            with self.subTest(source=source), self.assertRaises(ValueError):
                checked_plans(env)

    def test_invalid_build_matrix_and_dependencies(self):
        for change in [
            lambda b: b.pop("zig-safe"),
            lambda b: b["rust"].update(safety="unchecked"),
            lambda b: b["cpp"]["ldd"].clear(),
            lambda b: b["cpp"]["ldd"].append("libz.so.1 => /lib/x86_64-linux-gnu/libz.so.1 (0x111)"),
            lambda b: b["rust"]["ldd"].append("libfoo.so.1 => not found"),
            lambda b: b["blood"]["ldd"].append("libc.so.6 => /tmp/libc.so.6 (0x222)"),
            lambda b: b["blood"].pop("allocator_imports"),
            lambda b: b["blood"].update(allocator_imports=["other_allocator"]),
        ]:
            env = copy.deepcopy(self.env)
            change(env["builds"])
            with self.subTest(change=change), self.assertRaises(ValueError):
                checked_plans(env)
