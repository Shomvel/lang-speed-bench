"""Declarative runtime plans shared by the build plugins and offline replay."""
RUNTIMES = {"go": "safe", "java": "safe", "js": "safe", "js-bun": "safe", "js-bun-aot": "safe"}


def image_tag(recipe, runtime_lock):
    """The native recipe alone also identifies older images without the runtimes."""
    return f"full-recipe-{recipe[:12]}-rt-{runtime_lock[:12]}"


def plan_for(name, workloads):
    if name == "go":
        build = ["go", "build", "-trimpath", "-buildvcs=false", "-pgo=off",
                 "-ldflags=-w", "-o", "bench", "."]
        return dict(binary="bench", edit="driver.go", clean=[build], incremental=[build],
                    env=dict(CGO_ENABLED="0", GOAMD64="v3", GOTOOLCHAIN="local",
                             GOWORK="off", GOENV="off", GOPROXY="off"))
    if name == "java":
        compile = ["javac", "-g:none", "--release", "21", "-encoding", "UTF-8", "-d", "classes"]
        package = ["jar", "--create", "--file", "bench.jar", "--main-class", "Driver",
                   "--date=2024-01-01T00:00:00Z", "-C", "classes", "."]
        sources = [s.title().replace("-", "") + ".java" for s in workloads]
        return dict(binary="bench.jar", edit="Driver.java",
                    clean=[[*compile, "Driver.java", *sources], package],
                    incremental=[[*compile, "-cp", "classes", "Driver.java"], package],
                    runner=["java", "-Xmx6g", "-jar"])
    if name in ("js", "js-bun"):
        # No transformation or bundler. Never report a file copy as compilation.
        return dict(binary="driver.cjs", edit="driver.cjs", clean=[], incremental=[],
                    runner=["node"] if name == "js" else ["bun", "run"])
    if name == "js-bun-aot":
        build = ["bun", "build", "--compile", "--bytecode", "--no-compile-autoload-dotenv",
                 "--no-compile-autoload-bunfig", "--outfile", "bench", "driver.cjs"]
        if "bfs" in workloads:
            build.append("bfs/worker.cjs")
        return dict(binary="bench", edit="driver.cjs", clean=[build], incremental=[build])
    raise ValueError(f"unknown runtime: {name}")
