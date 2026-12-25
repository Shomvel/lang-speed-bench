"""The optional runtime matrix. Node and Bun stage exactly the same sources."""
from pathlib import Path
import shutil

from harness.runtime_contract import RUNTIMES, plan_for

VARIANTS = RUNTIMES
HERE = Path(__file__).parent


def driver(work, name, **parts):
    source = (HERE / (name + ".in")).read_text()
    for key, lines in parts.items():
        source = source.replace("@" + key + "@", "\n".join(lines))
    (work / name).write_text(source)


def prepare(work, workloads, variant):
    files = [slug for slug in workloads if slug != "http"]
    server = "http" in workloads
    if variant == "go":
        (work / "go.mod").write_text("module bench\n\ngo 1.24\n")
        (work / "input").mkdir()
        shutil.copyfile(HERE / "input.go.in", work / "input/input.go")
        for slug, src in workloads.items():
            shutil.copytree(src / "go", work / slug)
        driver(work, "driver.go",
               imports=[f'    {s.replace("-", "")} "bench/{s}"' for s in workloads],
               http=['    if args[0] == "http" {',
                     '        input.Require(len(args) == 3 && args[1] == "serve")',
                     '        http.Serve(args[2])', '        return', '    }'] if server else [],
               cases=[f'    case "{s}": run = {s.replace("-", "")}.Run' for s in files])
    elif variant == "java":
        for src in workloads.values():
            for path in (src / "java").glob("*.java"):
                shutil.copy(path, work)
        driver(work, "Driver.java",
               http=['            if (args[0].equals("http")) {',
                     '                require(args.length == 3 && args[1].equals("serve"));',
                     '                Http.serve(args[2]);', '                return;', '            }']
               if server else [],
               cases=[f'            case "{s}" -> {{ return {s.title().replace("-", "")}.run(mode, input); }}'
                      for s in files])
    else:
        for slug, src in workloads.items():
            shutil.copytree(src / "js", work / slug)
        cases = [f'    case "{s}": run = require("./{s}/main.cjs"); break;' for s in files]
        if server:
            cases.extend(['    case "http":',
                          '      if (mode !== "serve" || paths.length !== 1) process.exit(2);',
                          '      return require("./http/main.cjs")(paths[0]);'])
        driver(work, "driver.cjs", cases=cases)
        (work / "driver.cjs").chmod(0o755)
    return plan_for(variant, list(workloads))
