from pathlib import Path
import shutil

VARIANTS = {"blood": "safe"}


def prepare(work: Path, workloads, variant):
    dispatch = []
    for slug, path in workloads.items():
        for file in sorted((path / "blood").glob("*.blood")):
            if file.is_file():
                shutil.copyfile(file, work / (slug.replace("-", "_") + "_" + file.name))
        if slug != "http":
            name = slug.replace("-", "_")
            dispatch.append(f'if op == "{slug}" {{ return bench.{name}.run(mode, data, mut output) }}')
    net = '''if op == "http" && mode == "serve" {
        let port = std.num.parse_u16(first) ?? 0u16
        if port == 0 { return 2u8 }
        return bench.http.serve(port)?
    }'''
    template = (Path(__file__).parent / "driver.blood.in").read_text()
    call = "dispatch(op, mode, data, mut output)"
    needs = ""
    if "bfs" in workloads:
        needs = " needs { std.tasks.Tasks }"
        call = "provide { std.tasks.PoolTasks } { " + call + " }"
    (work / "main.blood").write_text(template.replace("@dispatch@", "\n    ".join(dispatch))
                                      .replace("@needs@", needs).replace("@call@", call)
                                      .replace("@http@", net if "http" in workloads else ""))
    (work / "package.blood").write_text('Package {\n    name: "bench"\n    src: "."\n    entry: "bench.main"\n}\n')
    commands = [["blood", "build", "--release", "--lto", "thin", "-o", "./bench"]]
    return dict(clean=commands, incremental=commands, binary="bench", edit="main.blood",
                env={"BLOOD_CPU": "x86-64-v3"})
