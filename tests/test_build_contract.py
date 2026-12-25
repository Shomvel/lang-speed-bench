"""Check paired receipts against real plugin plans and exercise HTTP-only dispatch."""
import copy
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from harness import build
from harness.build_contract import ALLOCATOR, checked_host, checked_plans
from harness.report import POLICY, RUNTIME
from harness.runtime_contract import RUNTIMES

RUN = build.ROOT / "results/20261224-linux-x86_64-v3/env.json"


def receipt(workloads):
    # Borrow actual Linux loader output, not the historical compiler flags.
    builds = json.loads(RUN.read_bytes())["builds"]
    paths = {slug: next((build.ROOT / "workloads").glob("*/" + slug)) for slug in workloads}
    sources = {str(p.relative_to(build.ROOT)): build.digest(p)
               for root in [build.HERE / "plugins", *paths.values()]
               for p in root.rglob("*") if p.is_file()}
    with tempfile.TemporaryDirectory() as scratch:
        for name, (plugin, safety) in build.plugins().items():
            work = Path(scratch) / "build" / name
            work.mkdir(parents=True)
            builds[name].update(safety=safety, plan=plugin.prepare(work, paths, name), debug_bytes=0)
    # The JSON round trip also removes aliases between clean and rebuild argv.
    return json.loads(json.dumps(dict(builds=builds, workloads=workloads, sources=sources, comparison=POLICY)))


def runtime_receipt(workloads):
    """Use the real staging paths and lock, with sample build times and ELF metadata."""
    env = receipt(workloads)
    lock = build.ROOT / "env/runtimes.lock.json"
    env["sources"]["env/runtimes.lock.json"] = build.digest(lock)
    env.update(comparison=RUNTIME, runtime_lock_sha256=build.digest(lock),
               runtimes={k: dict(sha256=v, version="test")
                         for package in json.loads(lock.read_text()).values()
                         for k, v in package["binaries"].items()})
    paths = {slug: next((build.ROOT / "workloads").glob("*/" + slug)) for slug in workloads}
    with tempfile.TemporaryDirectory() as tmp:
        for name, (plugin, safety) in build.plugins(runtimes=True).items():
            if name not in RUNTIMES:
                continue
            work = Path(tmp) / name
            work.mkdir()
            plan = plugin.prepare(work, paths, name)
            duration = 1 if plan["clean"] else None
            row = dict(clean_s=duration, incremental_s=duration, safety=safety, plan=plan,
                       bytes=1024, sha256="f" * 64, text_bytes=None, stripped_bytes=None)
            if name in ("js", "js-bun"):
                row.update(build.payload(name, work / plan["binary"]))
            elif name == "js-bun-aot":
                row.update(ldd=["libc.so.6 => /lib/x86_64-linux-gnu/libc.so.6"])
            elif name == "go":
                row.update(ldd=[], allocator_imports=[], debug_bytes=0, stripped_bytes=512, text_bytes=256)
            env["builds"][name] = row
    return env


class BuildContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = receipt(["mini-wasm", "http", "jq"])

    def test_single_workloads_and_full_suite(self):
        workloads = json.loads(RUN.read_bytes())["workloads"]
        for selected in [[slug] for slug in workloads] + [workloads]:
            with self.subTest(workloads=selected):
                checked_plans(receipt(selected))

    def test_runtime_contract_rejects_engine_source_and_compiler_drift(self):
        original = runtime_receipt(json.loads(RUN.read_bytes())["workloads"])
        checked_plans(original)
        for name, change in [
            ("go", lambda r: r["plan"]["env"].update(GOAMD64="v1")),
            ("go", lambda r: r.update(ldd=["libc.so.6"])),
            ("go", lambda r: r.update(text_bytes=True)),
            ("java", lambda r: r["plan"]["runner"].append("-Xint")),
            ("java", lambda r: r.update(text_bytes=100)),
            ("js", lambda r: r.update(clean_s=0)),
            ("js", lambda r: r["modules"].pop("bfs/worker.cjs")),
            ("js-bun", lambda r: r.update(sha256="0" * 64)),
            ("js-bun", lambda r: r["plan"].update(runner=["node"])),
            ("js-bun-aot", lambda r: r["plan"]["clean"][0].remove("--bytecode")),
            ("js-bun-aot", lambda r: r["plan"]["clean"][0].remove("bfs/worker.cjs")),
            ("js-bun-aot", lambda r: r["ldd"].append("libz.so.1 => /lib/x86_64-linux-gnu/libz.so.1")),
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                env = copy.deepcopy(original)
                change(env["builds"][name])
                checked_plans(env)
        for key in ("jdk/lib/server/libjvm.so", "bun/bin/bun"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "runtime identities"):
                env = copy.deepcopy(original)
                del env["runtimes"][key]
                checked_plans(env)

    def test_parallel_compile_barrier_and_failure(self):
        for fail in (True, False):
            started = threading.Barrier(2, timeout=5)
            completed = []

            def execute(cmd, **kwargs):
                if cmd == "link":
                    self.assertCountEqual(completed, ["a", "b"])
                else:
                    started.wait()
                    if fail and cmd == "a":
                        raise subprocess.CalledProcessError(1, cmd)
                completed.append(cmd)

            with patch.object(build.subprocess, "run", execute):
                if fail:
                    with self.assertRaises(subprocess.CalledProcessError):
                        build.run(["a", "b", "link"], None, {}, compile_jobs=2)
                    self.assertNotIn("link", completed)
                else:
                    build.run(["a", "b", "link"], None, {}, compile_jobs=2)
                    self.assertEqual(completed[-1], "link")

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
        for option in ("-Clto=thin", "-Cstrip=debuginfo"):
            changed = copy.deepcopy(env)
            changed["builds"]["rust"]["plan"]["incremental"][0].remove(option)
            with self.subTest(option=option), self.assertRaisesRegex(ValueError, "rust"):
                checked_plans(changed)

    @unittest.skipUnless(platform.system() == "Linux" and platform.machine() == "x86_64"
                         and shutil.which("rustc") and shutil.which("readelf"), "requires x86-64 Linux Rust")
    def test_rust_subset_keeps_symbols_without_standard_library_dwarf(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            plugin, _ = build.plugins()["rust"]
            plan = plugin.prepare(work, {"raster2d": build.ROOT / "workloads/atomic/raster2d"}, "rust")
            subprocess.run(plan["clean"][0], cwd=work, check=True, timeout=120)
            binary = work / plan["binary"]
            self.assertIn(".symtab", subprocess.check_output(["readelf", "-SW", binary], text=True))
            self.assertEqual(build.inspect(binary)["debug_bytes"], 0)

    def test_unaligned_flags_and_driver(self):
        for name, change in [
            ("cpp", lambda p: p.update(compile_jobs=1)),
            ("blood", lambda p: p["clean"][0].append("--symbols")),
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
        for source in ("harness/plugins/driver.rs.in", "workloads/atomic/http/rust/Cargo.toml",
                       "harness/plugins/build.zig"):
            env = copy.deepcopy(self.env)
            env["sources"][source] = "0" * 64
            with self.subTest(source=source), self.assertRaises(ValueError):
                checked_plans(env)

    def test_allocator_imports_include_array_sized_and_aligned_operators(self):
        for name in ("_ZdlPvm@CXXABI_1.3.9", "_ZdaPvmSt11align_val_t@CXXABI_1.3.11",
                     "_ZdlPvSt11align_val_t", "_ZnamSt11align_val_t", "_Znwm@GLIBCXX_3.4"):
            self.assertIsNotNone(ALLOCATOR.fullmatch(name))
        self.assertIsNone(ALLOCATOR.fullmatch("_ZdlPvm_fake"))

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

    def test_invalid_build_measurements(self):
        for field, value in [("debug_bytes", 1), ("debug_bytes", False),
                             ("clean_s", 0), ("clean_s", float("inf")), ("incremental_s", float("nan")),
                             ("incremental_s", -1), ("clean_s", True), ("bytes", 0),
                             ("stripped_bytes", 2.5), ("text_bytes", False), ("text_bytes", 1 << 32),
                             ("sha256", "A" * 64), ("sha256", "1" * 63)]:
            env = copy.deepcopy(self.env)
            env["builds"]["cpp"][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                checked_plans(env)


class HttpOnlyDriver(unittest.TestCase):
    # Isolate generated dispatch from Linux epoll, Cargo downloads and actual network I/O.
    def check_driver(self, name, stub, command):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            language = name.split("-")[0]
            driver = "main.rs" if language == "rust" else "main.zig"
            source = work / "source" / language
            source.mkdir(parents=True)
            (source / driver).write_text(stub)
            if name == "rust":
                for manifest in ("Cargo.toml", "Cargo.lock"):
                    (source / manifest).touch()
            plugin, _ = build.plugins()[name]
            plugin.prepare(work, {"http": source.parent}, name)
            subprocess.run(command, cwd=work, check=True, timeout=120)
            for args, code, output in [(["--build-id"], 0, b"driver-v1\n"),
                                       (["http", "serve", "8080"], 0, b""),
                                       (["http", "serve", "8081"], 2, b""),
                                       (["jq", "name", driver], 2, b"")]:
                result = subprocess.run(["./bench", *args], cwd=work, capture_output=True, timeout=5)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (code, output, b""))

    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_rust(self):
        self.check_driver("rust", 'pub fn serve(p: &str) -> Result<(), ()> {'
                          'if p == "8080" { Ok(()) } else { Err(()) } }',
                          ["rustc", "--edition=2021", "-Dwarnings", "main.rs", "-o", "bench"])

    @unittest.skipUnless(shutil.which("zig"), "requires Zig 0.14.1")
    def test_zig(self):
        if subprocess.check_output(["zig", "version"], text=True).strip() != "0.14.1":
            self.skipTest("requires Zig 0.14.1")
        self.check_driver("zig-safe", 'pub fn serve(p: []const u8) !void {'
                          'if (!@import("std").mem.eql(u8, p, "8080")) return error.BadPort; }',
                          ["zig", "build-exe", "main.zig", "-lc", "-femit-bin=bench"])


class HostContract(unittest.TestCase):
    def setUp(self):
        # The guest preflight fields and helper commands also exist on the published full run.
        self.env = json.loads(RUN.read_bytes())

    def test_resource_minima_and_alternative_lzcnt_name(self):
        r = self.env["resources"]
        r.update(cpu_quota=8.0, memory_bytes=15 << 30, disk_bytes=60 << 30, free_bytes=8 << 30)
        r["common_features"] = sorted(set(r["common_features"]) - {"abm"} | {"lzcnt"})
        checked_host(self.env)
        for field, value in [
            ("os", "Ubuntu 22.04 LTS"), ("kernel", "Darwin"), ("machine", "aarch64"), ("x86_64_v3", 1),
            ("common_features", sorted(set(r["common_features"]) - {"avx2"})),
            ("common_features", sorted(set(r["common_features"]) - {"lzcnt"})),
            ("affinity", list(range(1, 9))), ("affinity", [False, *range(1, 8)]), ("nproc", 7),
            ("cpu_quota", 7.9), ("cpu_quota", float("nan")), ("free_bytes", 100 << 30),
            ("free_bytes", r["free_bytes"] - 1), ("memory_bytes", r["memory_bytes"] - 1),
            ("disk_bytes", r["disk_bytes"] - 1),
        ]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                checked_host(dict(self.env, resources={**r, field: value}))

    def test_build_budget_does_not_expand_on_a_larger_host(self):
        resources = dict(self.env["resources"], affinity=list(range(16)), nproc=16, cpu_quota=16)
        with self.assertRaisesRegex(ValueError, "affinity"):
            checked_host(dict(self.env, resources=resources, comparison=POLICY))

    def test_helper_provenance_and_method(self):
        for helper, field, value in [
            ("accounting", "clock", "CLOCK_REALTIME"), ("accounting", "memory", "polling"),
            ("accounting", "sha256", "x" * 64), ("latency_client", "sha256", ""),
            ("latency_client", "method", "average"),
            ("latency_client", "command", [*self.env["latency_client"]["command"], "-march=native"]),
            ("accounting", "command", [*self.env["accounting"]["command"][:-1], "/elsewhere/account"]),
        ]:
            env = {**self.env, helper: {**self.env[helper], field: value}}
            with self.subTest(helper=helper, field=field), self.assertRaises(ValueError):
                checked_host(env)
        self.env.pop("latency_client")
        with self.assertRaises(ValueError):
            checked_host(self.env)
        self.env["workloads"].remove("http")
        checked_host(self.env)
