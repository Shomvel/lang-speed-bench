"""Untimed index growth and rejection checks for the built suite binaries."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile


def fixtures():
    # Short targets and repeated dependency lists exceed the initial edge
    # budget. Resolve both the oldest and newest spans after reallocation.
    names = [f"p{i:02d}" for i in range(48)]
    deps = [[name, "*"] for name in names]
    releases = [[f"1.0.{i}", deps[:33 + i]] for i in range(16)]
    packages = [["A-0_", releases]] + [[name, [["1.0.0", []]]] for name in names]
    projects = [["early", "0.0.0", [["A-0_", "=1.0.0"]]],
                ["late", "0.0.0", [["A-0_", ">=1.0.1,<2"]]]]
    lines = []
    for project, version, count in (("early", "1.0.0", 33), ("late", "1.0.15", 48)):
        labels = [name + "@1.0.0" for name in names[:count]]
        lines.extend([f"# {project}@0.0.0", *labels, f"A-0_@{version} " + " ".join(labels), "."])
    yield "dense", [packages, projects], ("\n".join(lines) + "\n").encode()

    # Invalid names must fail even when they don't participate in linking.
    for name in ("", "a.b", "a b", "a/b", "a\\b", "a\x7f"):
        package = [name, [["1.0.0", []]]]
        yield f"package {name!r}", [[package], [["q", "0.0.0", []]]], None
    package = ["a", [["1.0.0", []]]]
    for req in ("", "^", ">=x1", "=>1", "^1.", "1.2.3.4", "~123456789", "1,", "1,,2",
                "=01", "<=1.01", ">=1..2", ".1", "==1", ">>1", "=*1", "1,>=1,"):
        project = ["q", "0.0.0", [["a", req]]]
        yield f"requirement {req!r}", [[package], [project]], None
    for req in ("^1", "~1.0", "=1.0.0", ">=1,<=1.0", ">0.99999999.0,<2", "1.0.0"):
        project = ["q", "0.0.0", [["a", req]]]
        yield f"match {req!r}", [[package], [project]], b"# q@0.0.0\na@1.0.0\n.\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", nargs="+", type=Path)
    binaries = [exe.resolve(strict=True) for exe in parser.parse_args().binaries]
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "index.json"
        for count, (label, data, expected) in enumerate(fixtures(), 1):
            path.write_text(json.dumps(data, separators=(",", ":")), encoding="ascii")
            for exe in binaries:
                p = subprocess.run([exe, "mini-uv", "resolve", path.name], cwd=scratch,
                                   capture_output=True, timeout=30)
                ok = (p.returncode == 0 and p.stdout == expected) if expected is not None else (
                    p.returncode > 0 and not p.stdout)
                if not ok or p.stderr:
                    raise SystemExit(f"{exe} failed {label}: status {p.returncode}, "
                                     f"stderr {p.stderr[:180]!r}, output {p.stdout[:180]!r}")
    print(f"{len(binaries)} binaries: {count} mini-uv cases passed per binary")


if __name__ == "__main__":
    main()
