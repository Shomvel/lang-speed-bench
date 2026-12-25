"""Replay versioned host and compiler contracts from data, never commands."""
import math
import re

from harness.report import MODERN, POLICY, RUNTIME, V1
from harness.runtime_contract import RUNTIMES, plan_for

SAFETY = {"blood": "safe", "cpp": "unchecked", "rust": "safe",
          "zig-safe": "safe", "zig-fast": "unchecked"}
ALLOCATOR = re.compile(r"(?:malloc|calloc|free|realloc|posix_memalign|aligned_alloc|mmap(?:64)?|"
                       r"munmap|malloc_usable_size|_Zn[wa]m(?:St11align_val_t)?|"
                       r"_Zd[la]Pvm?(?:St11align_val_t)?)(?:@(?:GLIBC(?:XX)?|CXXABI)_[0-9.]+)?")
ATOMIC = {"zlib", "jq", "http", "btree", "bfs", "raster2d", "cdcl-sat"}
SUBSYSTEMS = {"mini-wasm", "mini-sql", "mini-uv"}
SHA256 = re.compile(r"[0-9a-f]{64}")
GIB = 1 << 30
V3 = set("cx16 lahf_lm popcnt sse4_1 sse4_2 ssse3 avx avx2 bmi1 bmi2 f16c fma movbe xsave".split())

# These choices are not visible in the compiler argv. The Git verifier checks
# the reported digests against the source tree; archive replay has only harness/.
RUST_DRIVER = "b721a913bdbc88a05387ee0a4b0e0ecab4605f357e5582662ba8a7b7b95f5bfe"  # forbid(unsafe_code)
HTTP_PROFILE = "b1065ead2fa876dae50a6ff94b2b7c91702d2bc706682d3dcf2eff811690036b"  # thin LTO
HTTP_LOCK = "4261039ead7ada94a61ebcfb966c6cffa4cfd4efb7d2bc7c39dc805086852b1e"
ZIG_BUILD = {
    V1: "25e20f76a8620320c3a4cb280ed8c9e37c86eff74064aa03a9b731bbc798be8b",
    POLICY: "b76a580e84dfd250cbf60fca773bf9671eab64ee0f207e291ca28d164ded1b45",
}


def _prefix(path, suffix):
    # Only these specific argv/env positions may refer to guest directories.
    if not isinstance(path, str) or not path.endswith("/" + suffix):
        raise ValueError(f"expected guest path ending in {suffix}")
    root = path[:-len(suffix)-1]
    if (not root.startswith("/") or not root.isprintable()
            or any(x in ("", ".", "..") for x in root.split("/")[1:])):
        raise ValueError("invalid guest directory")
    return root


def _directories(builds):
    source = builds["cpp"]["plan"]["clean"][0][-3]
    checkout = _prefix(source, "workloads/" + source.rpartition("/workloads/")[2])
    cache = builds["zig-safe"]["plan"]["env"]["ZIG_GLOBAL_CACHE_DIR"]
    return checkout, _prefix(cache, "build/zig-safe/global-cache")


def checked_host(env):
    """Replay env/verify.py resource minima and the measurement helper builds."""
    try:
        r = env["resources"]
        flags = set(r["common_features"])
        if (not re.fullmatch(r"Ubuntu 24\.04(?:\.\d+)?(?: LTS)?", r["os"])
                or not re.fullmatch(r"\d+\.\d+(?:\.\d+)*\+?", r["kernel"])
                or r["machine"] != "x86_64" or r["x86_64_v3"] is not True
                or not V3 <= flags or not flags.intersection({"abm", "lzcnt"})):
            raise ValueError("expected x86-64-v3 Ubuntu 24.04")
        cpus = r["affinity"]
        if env.get("comparison") in MODERN and cpus != list(range(8)):
            raise ValueError("builds require affinity limited to CPUs 0-7")
        if (any(type(n) is not int or n < 0 for n in cpus) or cpus != sorted(set(cpus))
                or not set(range(8)) <= set(cpus) or type(r["nproc"]) is not int
                or type(r["cpu_quota"]) not in (int, float) or not 8 <= r["cpu_quota"] <= r["nproc"]):
            raise ValueError("insufficient CPU affinity or quota")
        if (any(type(r[k]) is not int for k in ("memory_bytes", "disk_bytes", "free_bytes"))
                or r["memory_bytes"] < 15 * GIB or r["disk_bytes"] < 60 * GIB
                or not 8 * GIB <= r["free_bytes"] <= r["disk_bytes"]):
            raise ValueError("insufficient guest memory or disk")

        checkout, scratch = _directories(env["builds"])
        accounting = env["accounting"]
        if (accounting["clock"] != "CLOCK_MONOTONIC"
                or accounting["memory"] != "sum of wait4 worker peaks; live VmHWM for HTTP"
                or not SHA256.fullmatch(accounting["sha256"])
                or accounting["command"] != ["clang", "-std=c17", "-O2", "-Wall", "-Wextra", "-Werror",
                                              checkout + "/harness/account.c", "-o", scratch + "/account"]):
            raise ValueError("invalid worker accounting helper")
        if ("http" in env["workloads"]) != ("latency_client" in env):
            raise ValueError("unexpected or missing HTTP client")
        if "latency_client" in env:
            client = env["latency_client"]
            if (client["method"] != "closed loop, nearest rank, upper bucket edge"
                    or not SHA256.fullmatch(client["sha256"])
                    or client["command"] != ["clang++", "-std=c++20", "-O3", "-pthread",
                                             "-fno-exceptions", "-fno-rtti",
                                             checkout + "/harness/latency.cpp", "-o", scratch + "/latency"]):
                raise ValueError("invalid HTTP client helper")
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError("malformed host receipt") from exc


def _cpp(workloads, sources, policy, root=""):
    flags = ["clang++", "-std=c++20", "-O3", "-march=x86-64-v3", "-flto=thin",
             "-fno-exceptions", "-fno-rtti", "-ffp-contract=off", "-fno-math-errno",
             "-DNDEBUG", "-pthread"]
    commands, objects = [], []
    for slug in workloads:
        kind = "atomic" if slug in ATOMIC else "subsystems"
        prefix = f"workloads/{kind}/{slug}/cpp/"
        units = sorted(p for p in sources if p.startswith(prefix) and p.endswith(".cpp"))
        if prefix + "main.cpp" not in units:
            raise ValueError(f"missing C++ main for {slug}")
        for path in units:
            stem = path[len(prefix):-4]
            if not re.fullmatch(r"[\w-]+", stem):
                raise ValueError(f"invalid C++ unit for {slug}")
            obj = f"{slug}-{stem}.o"
            objects.append(obj)
            commands.append(flags + ["-c", root + path, "-o", obj])
    rebuild = [flags + ["-c", "driver.cpp", "-o", "driver.o"],
               flags + ["-fuse-ld=lld", "driver.o", *objects, "-o", "bench"]]
    plan = dict(clean=commands + rebuild, incremental=rebuild, binary="bench", edit="driver.cpp")
    if policy in MODERN:
        plan["compile_jobs"] = 8
    return plan


def _plans(workloads, sources, policy):
    plans = {"cpp": _cpp(workloads, sources, policy)}

    def single(name, command, edit, binary, env):
        plans[name] = dict(clean=[command], incremental=[command], edit=edit, binary=binary, env=env)

    if sources.get("harness/plugins/build.zig") != ZIG_BUILD[POLICY if policy in MODERN else policy]:
        raise ValueError("unexpected Zig build script")
    symbols = ["--symbols"] if policy == V1 else []
    single("blood", ["blood", "build", "--release", *symbols, "-o", "./bench"],
           "main.blood", "bench", {"BLOOD_CPU": "x86-64-v3"})
    for name, mode in [("zig-safe", "ReleaseSafe"), ("zig-fast", "ReleaseFast")]:
        single(name, ["zig", "build", "-Doptimize=" + mode, "-Dcpu=x86_64_v3"],
               "main.zig", "zig-out/bin/bench", {"ZIG_GLOBAL_CACHE_DIR": f"build/{name}/global-cache"})

    if sources.get("harness/plugins/driver.rs.in") != RUST_DRIVER:
        raise ValueError("unexpected Rust safety driver")
    flags = ["-Copt-level=3", "-Ctarget-cpu=x86-64-v3", "-Cpanic=abort", "-Ccodegen-units=1"]
    if "http" in workloads:
        if (sources.get("workloads/atomic/http/rust/Cargo.toml") != HTTP_PROFILE
                or sources.get("workloads/atomic/http/rust/Cargo.lock") != HTTP_LOCK):
            raise ValueError("unexpected Cargo release profile or dependency lock")
        single("rust", ["cargo", "build", "--frozen", "--release"],
               "main.rs", "target/release/bench-http", {"RUSTFLAGS": " ".join(flags)})
    else:
        strip = ["-Cstrip=debuginfo"] if policy in MODERN else []
        single("rust", ["rustc", "--edition=2021", *flags, "-Clto=thin", *strip, "main.rs", "-o", "bench"],
               "main.rs", "bench", {})
    return plans


def _dependencies(name, lines):
    # The locked Ubuntu image has a small, fixed set of runtime libraries.
    # Compare resolved identities, not randomized ELF load addresses.
    allowed = {"libc.so.6"}
    if name in ("cpp", "rust"):
        allowed.add("libgcc_s.so.1")
    if name == "cpp":
        allowed.update({"libm.so.6", "libstdc++.so.6"})
    if name == "js-bun-aot":
        allowed.update({"libpthread.so.0", "libdl.so.2", "libm.so.6"})
    permitted = {"linux-vdso.so.1", "/lib64/ld-linux-x86-64.so.2"}
    permitted.update(f"{lib} => /lib/x86_64-linux-gnu/{lib}" for lib in allowed)
    resolved = [re.sub(r" \(0x[0-9a-f]+\)$", "", line.strip()) for line in lines]
    # Subset builds can drop libraries through linker garbage collection.
    if ("libc.so.6 => /lib/x86_64-linux-gnu/libc.so.6" not in resolved
            or len(set(resolved)) != len(resolved) or set(resolved) - permitted):
        raise ValueError(f"unexpected runtime dependencies for {name}")
    return sorted(resolved)


def checked_runtimes(env):
    runtimes = env["runtimes"]
    files = {"go/bin/go", "jdk/bin/java", "jdk/bin/javac", "jdk/bin/jar", "jdk/lib/modules",
             "jdk/lib/server/libjvm.so", "node/bin/node", "bun/bin/bun"}
    if (set(runtimes) != files or not SHA256.fullmatch(env["runtime_lock_sha256"])
            or env["runtime_lock_sha256"] != env["sources"]["env/runtimes.lock.json"]
            or any(not SHA256.fullmatch(v["sha256"]) or ("/bin/" in k and not v["version"])
                   for k, v in runtimes.items())):
        raise ValueError("missing runtime identities")
    result = {}
    for name, safety in RUNTIMES.items():
        row = env["builds"][name]
        plan = plan_for(name, env["workloads"])
        if row["safety"] != safety or row["plan"] != plan:
            raise ValueError(f"unexpected {name} plan or safety label")
        if type(row["bytes"]) is not int or row["bytes"] <= 0 or not SHA256.fullmatch(row["sha256"]):
            raise ValueError(f"invalid {name} artifact")
        for t in row["clean_s"], row["incremental_s"]:
            if plan["clean"]:
                if type(t) not in (float, int) or not math.isfinite(t) or t <= 0:
                    raise ValueError(f"invalid {name} build time")
            elif t is not None:
                raise ValueError("source launches do not have a build time")
        result[name] = dict(plan=plan, safety=safety)
        if name == "go":
            if (row["ldd"] != [] or row["allocator_imports"] != []
                    or type(row["debug_bytes"]) is not int or row["debug_bytes"] != 0
                    or any(type(row[key]) is not int for key in ("text_bytes", "stripped_bytes"))
                    or not 0 < row["text_bytes"] <= min(row["stripped_bytes"], row["bytes"])):
                raise ValueError("expected a static Go ELF without DWARF")
        elif row["stripped_bytes"] is not None or row["text_bytes"] is not None:
            raise ValueError(f"non-comparable application text size for {name}")
        if name == "js-bun-aot":
            result[name]["ldd"] = _dependencies(name, row["ldd"])
        if name in ("js", "js-bun"):
            modules = {path.split("/")[2] + "/" + path.split("/")[-1]: sha
                       for path, sha in env["sources"].items()
                       if path.startswith("workloads/") and "/js/" in path and path.endswith(".cjs")}
            if (row["modules"] != modules or not all(s + "/main.cjs" in modules for s in env["workloads"])
                    or row["bytes"] != env["builds"]["js"]["bytes"]
                    or row["sha256"] != env["builds"]["js"]["sha256"]):
                raise ValueError("JavaScript sources differ across engines")
    return result


def checked_plans(env):
    """Validate a paired receipt; return comparable, JSON-ready build data."""
    try:
        builds, workloads, sources = env["builds"], env["workloads"], env["sources"]
        policy = env["comparison"]
        extended = policy == RUNTIME
        if (not isinstance(workloads, list) or not workloads or len(set(workloads)) != len(workloads)
                or set(workloads) - ATOMIC - SUBSYSTEMS
                or set(builds) != set(SAFETY | RUNTIMES if extended else SAFETY)):
            raise ValueError("wrong build matrix or workload list")
        if extended != ("runtimes" in env):
            raise ValueError("missing or unexpected runtime lock")
        expected = _plans(workloads, sources, policy)
        checkout, scratch = _directories(builds)
        result = {}
        for name, safety in SAFETY.items():
            row = builds[name]
            plan = expected[name]
            if name == "cpp":
                plan = _cpp(workloads, sources, policy, checkout + "/")
            elif name.startswith("zig-"):
                plan = dict(plan, env={"ZIG_GLOBAL_CACHE_DIR": f"{scratch}/build/{name}/global-cache"})
            if row["safety"] != safety or row["plan"] != plan:
                raise ValueError(f"unexpected {name} build plan or safety label")
            if any(type(t) not in (int, float) or not math.isfinite(t) or t <= 0
                   for t in (row["clean_s"], row["incremental_s"])):
                raise ValueError(f"invalid {name} build duration")
            sizes = [row[k] for k in ("bytes", "stripped_bytes", "text_bytes")]
            if policy in MODERN and (type(row["debug_bytes"]) is not int or row["debug_bytes"] != 0):
                raise ValueError(f"unexpected {name} debug sections")
            if (not SHA256.fullmatch(row["sha256"]) or any(type(b) is not int or b <= 0 for b in sizes)
                    or sizes[2] > min(sizes[:2])):
                raise ValueError(f"invalid {name} binary metadata")
            imports = row["allocator_imports"]
            if (not imports or not all(ALLOCATOR.fullmatch(s) for s in imports)
                    or imports != sorted(set(imports))):
                raise ValueError(f"invalid allocator imports for {name}")
            result[name] = dict(safety=safety, plan=expected[name], ldd=_dependencies(name, row["ldd"]),
                                allocator_imports=imports)
        if extended:
            result.update(checked_runtimes(env))
        return result
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError("malformed build receipt") from exc
