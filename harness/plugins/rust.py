from pathlib import Path
import shutil

VARIANTS = {"rust": "safe"}


def prepare(work: Path, workloads, variant):
    mods, arms = [], []
    for slug, path in workloads.items():
        name = slug.replace("-", "_")
        mods.append(f'#[path="{path}/rust/main.rs"] mod {name};')
        if slug != "http":
            arms.append(f'"{slug}" => {name}::run(&args[1], &input)?,')
    net = 'if args[0] == "http" && args[1] == "serve" { return http::serve(&args[2]); }'
    template = (Path(__file__).parent / "driver.rs.in").read_text()
    # An HTTP-only driver has no file operation from which to infer the output type.
    prefix, files, suffix = template.split("    @files@\n")
    main = prefix + (files if arms else "    Err(())\n") + suffix
    (work / "main.rs").write_text(main.replace("@mods@", "\n".join(mods))
                                  .replace("@arms@", "\n            ".join(arms))
                                  .replace("@http@", net if "http" in workloads else ""))
    flags = ["-Copt-level=3", "-Ctarget-cpu=x86-64-v3", "-Cpanic=abort", "-Ccodegen-units=1"]
    env = {}
    if "http" in workloads:
        for f in ["Cargo.toml", "Cargo.lock"]:
            shutil.copyfile(workloads["http"] / "rust" / f, work / f)
        env["RUSTFLAGS"] = " ".join(flags)
        commands = [["cargo", "build", "--frozen", "--release"]]
        binary = "target/release/bench-http"
    else:
        # As in Cargo release builds, strip DWARF from the prebuilt standard
        # library but retain symbols for disassembly.
        commands = [["rustc", "--edition=2021", *flags, "-Clto=thin",
                     "-Cstrip=debuginfo", "main.rs", "-o", "bench"]]
        binary = "bench"
    return dict(clean=commands, incremental=commands, binary=binary, edit="main.rs", env=env)
