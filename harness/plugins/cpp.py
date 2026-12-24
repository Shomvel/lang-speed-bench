from pathlib import Path

VARIANTS = {"cpp": "unchecked"}


def prepare(work: Path, workloads, variant):
    flags = ["clang++", "-std=c++20", "-O3", "-march=x86-64-v3", "-flto=thin",
             "-fno-exceptions", "-fno-rtti", "-ffp-contract=off", "-fno-math-errno",
             "-DNDEBUG", "-pthread"]
    decls, dispatch, commands, objects = [], [], [], []
    for slug, source in workloads.items():
        fn = "bench_" + slug.replace("-", "_")
        if slug == "http":
            decls.append("bool bench_http(std::string_view);")
            dispatch.append('if (op == "http" && mode == "serve") return bench_http(argv[3]) ? 0 : 2;')
        else:
            decls.append(f"bool {fn}(std::string_view, std::span<const uint8_t>, std::vector<uint8_t>&);")
            dispatch.append(f'if (op == "{slug}") run = {fn};')
        for path in sorted((source / "cpp").glob("*.cpp")):
            obj = slug + "-" + path.stem + ".o"
            objects.append(obj)
            commands.append(flags + ["-c", str(path), "-o", obj])
    driver = (Path(__file__).parent / "driver.cpp.in").read_text()
    (work / "driver.cpp").write_text(driver.replace("@decls@", "\n".join(decls))
                                     .replace("@dispatch@", "\n    ".join(dispatch)))
    changed = [flags + ["-c", "driver.cpp", "-o", "driver.o"],
               flags + ["-fuse-ld=lld", "driver.o", *objects, "-o", "bench"]]
    return dict(clean=commands + changed, incremental=changed, binary="bench", edit="driver.cpp",
                compile_jobs=8)
