from pathlib import Path
import shutil

VARIANTS = {"zig-safe": "safe", "zig-fast": "unchecked"}


def prepare(work: Path, workloads, variant):
    dispatch = []
    for slug, path in workloads.items():
        shutil.copytree(path / "zig", work / slug)
        call = f'@import("{slug}/main.zig").run(a, mode, input)'
        if slug != "http":
            dispatch.append(f'if (eq(op, "{slug}")) return {call};')
    if not dispatch:
        # All file commands are invalid in an HTTP-only build.
        dispatch = ["_ = op;", "_ = mode;", "_ = input;"]
    net = 'if (eq(args[1], "http") and eq(args[2], "serve")) return @import("http/main.zig").serve(args[3]);'
    template = Path(__file__).parent
    main = (template / "driver.zig.in").read_text()
    (work / "main.zig").write_text(main.replace("@dispatch@", "\n    ".join(dispatch))
                                  .replace("@http@", net if "http" in workloads else ""))
    shutil.copyfile(template / "build.zig", work / "build.zig")
    mode = "ReleaseSafe" if variant == "zig-safe" else "ReleaseFast"
    commands = [["zig", "build", "-Doptimize=" + mode, "-Dcpu=x86_64_v3"]]
    return dict(clean=commands, incremental=commands, edit="main.zig", binary="zig-out/bin/bench",
                env={"ZIG_GLOBAL_CACHE_DIR": str(work / "global-cache")})
