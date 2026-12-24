"""Replay the paired-v1 compiler contract using receipt data, never commands."""
import re


SAFETY = {"blood": "safe", "cpp": "unchecked", "rust": "safe",
          "zig-safe": "safe", "zig-fast": "unchecked"}
ALLOCATOR = re.compile(r"(?:malloc|calloc|free|realloc|posix_memalign|aligned_alloc|mmap(?:64)?|"
                       r"munmap|malloc_usable_size|_Znwm|_Znam|_ZdlPv|_ZdaPv)(?:@GLIBC(?:XX)?_[0-9.]+)?")
ATOMIC = {"zlib", "jq", "http", "btree", "bfs", "raster2d", "cdcl-sat"}
SUBSYSTEMS = {"mini-wasm", "mini-sql", "mini-uv"}

# These choices are not visible in the compiler argv. The Git verifier checks
# the reported digests against the source tree; archive replay has only harness/.
RUST_DRIVER = "549b7b1e71840fc1315ca8a4fb6aad10b048dac151cfa8c44cc5b6746a5cea49"  # forbid(unsafe_code)
HTTP_PROFILE = "b1065ead2fa876dae50a6ff94b2b7c91702d2bc706682d3dcf2eff811690036b"  # thin LTO
HTTP_LOCK = "4261039ead7ada94a61ebcfb966c6cffa4cfd4efb7d2bc7c39dc805086852b1e"


def _prefix(path, suffix):
    # Only these specific argv/env positions may refer to guest directories.
    if not isinstance(path, str) or not path.endswith("/" + suffix):
        raise ValueError(f"expected guest path ending in {suffix}")
    root = path[:-len(suffix)-1]
    if (not root.startswith("/") or not root.isprintable()
            or any(x in ("", ".", "..") for x in root.split("/")[1:])):
        raise ValueError("invalid guest directory")
    return root


def _cpp(workloads, sources, root=""):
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
    return dict(clean=commands + rebuild, incremental=rebuild, binary="bench", edit="driver.cpp")


def _plans(workloads, sources):
    plans = {"cpp": _cpp(workloads, sources)}

    def single(name, command, edit, binary, env):
        plans[name] = dict(clean=[command], incremental=[command], edit=edit, binary=binary, env=env)

    single("blood", ["blood", "build", "--release", "--symbols", "-o", "./bench"],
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
        single("rust", ["rustc", "--edition=2021", *flags, "-Clto=thin", "main.rs", "-o", "bench"],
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
    permitted = {"linux-vdso.so.1", "/lib64/ld-linux-x86-64.so.2"}
    permitted.update(f"{lib} => /lib/x86_64-linux-gnu/{lib}" for lib in allowed)
    resolved = [re.sub(r" \(0x[0-9a-f]+\)$", "", line.strip()) for line in lines]
    # Subset builds can drop libraries through linker garbage collection.
    if ("libc.so.6 => /lib/x86_64-linux-gnu/libc.so.6" not in resolved
            or len(set(resolved)) != len(resolved) or set(resolved) - permitted):
        raise ValueError(f"unexpected runtime dependencies for {name}")
    return sorted(resolved)


def checked_plans(env):
    """Validate a paired-v1 receipt; return comparable, JSON-ready build data."""
    try:
        builds, workloads, sources = env["builds"], env["workloads"], env["sources"]
        if (not isinstance(workloads, list) or not workloads or len(set(workloads)) != len(workloads)
                or set(workloads) - ATOMIC - SUBSYSTEMS or set(builds) != set(SAFETY)):
            raise ValueError("wrong build matrix or workload list")
        expected = _plans(workloads, sources)
        checkout = _prefix(builds["cpp"]["plan"]["clean"][0][-3], expected["cpp"]["clean"][0][-3])
        scratch = _prefix(builds["zig-safe"]["plan"]["env"]["ZIG_GLOBAL_CACHE_DIR"],
                          "build/zig-safe/global-cache")
        result = {}
        for name, safety in SAFETY.items():
            row = builds[name]
            plan = expected[name]
            if name == "cpp":
                plan = _cpp(workloads, sources, checkout + "/")
            elif name.startswith("zig-"):
                plan = dict(plan, env={"ZIG_GLOBAL_CACHE_DIR": f"{scratch}/build/{name}/global-cache"})
            if row["safety"] != safety or row["plan"] != plan:
                raise ValueError(f"unexpected {name} build plan or safety label")
            imports = row["allocator_imports"]
            if (not imports or not all(ALLOCATOR.fullmatch(s) for s in imports)
                    or imports != sorted(set(imports))):
                raise ValueError(f"invalid allocator imports for {name}")
            result[name] = dict(safety=safety, plan=expected[name], ldd=_dependencies(name, row["ldd"]),
                                allocator_imports=imports)
        return result
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError("malformed build receipt") from exc
