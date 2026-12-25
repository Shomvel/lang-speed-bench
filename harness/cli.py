#!/usr/bin/env python3
"""Unified CLI entrypoint for lang-speed-bench."""
import argparse
from contextlib import redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness import report
from harness.run_all import DEFAULT as WORKLOADS
from harness.runtime_contract import RUNTIMES, image_tag
from harness.verify_results import verify as verify_receipt

LATEST_RUN = ROOT / "results" / "20261224-linux-x86_64-v3-paired-v2"
GHCR_REPO = "ghcr.io/shomvel/lang-speed-bench"
LOCAL_FULL = "lang-speed-bench:full"
LOCAL_BASE = "lang-speed-bench:base"
GIB = 1 << 30
V3_FLAGS = set("cx16 lahf_lm popcnt sse4_1 sse4_2 ssse3 avx avx2 bmi1 bmi2 f16c fma movbe xsave".split())


def recipe_sha256():
    sources = [
        "env/Dockerfile",
        "env/install-tools.sh",
        "env/tools.lock.json",
        "harness/datasets.lock.json",
        "workloads/atomic/http/rust/Cargo.lock",
    ]
    contents = {s: hashlib.sha256((ROOT / s).read_bytes()).hexdigest() for s in sources}
    return hashlib.sha256(json.dumps(contents, sort_keys=True).encode()).hexdigest()


def docker_has_image(tag):
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "image", "inspect", tag],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def resolve_image(explicit=None, *, pull=False, runtimes=False):
    if explicit:
        return explicit
    if pull and runtimes and not os.environ.get("LANGBENCH_IMAGE"):
        return pull_image("full", runtimes=True)
    for candidate in (os.environ.get("LANGBENCH_IMAGE"), LOCAL_FULL, f"{GHCR_REPO}:full"):
        if candidate and docker_has_image(candidate):
            return candidate
    if pull:
        return pull_image("full", runtimes=runtimes)
    raise SystemExit(
        "No benchmark image found locally.\n"
        "Run './bench image pull' (prebuilt GHCR image) or './bench image build' (local build)."
    )


def pull_image(layer="full", *, runtimes=False):
    if not shutil.which("docker"):
        raise SystemExit("docker is not installed or not in PATH")
    recipe = recipe_sha256()[:12]
    candidates = [f"{GHCR_REPO}:{layer}-recipe-{recipe}", f"{GHCR_REPO}:{layer}"]
    if layer == "full":
        lock = hashlib.sha256((ROOT / "env/runtimes.lock.json").read_bytes()).hexdigest()
        tag = f"{GHCR_REPO}:{image_tag(recipe, lock)}"
        candidates = [tag] if runtimes else [tag, *candidates]
    for tag in candidates:
        print(f"Pulling {tag} ...", flush=True)
        res = subprocess.run(["docker", "pull", "--platform", "linux/amd64", tag])
        if res.returncode == 0:
            local_tag = LOCAL_FULL if layer == "full" else "lang-speed-bench:v1"
            subprocess.run(["docker", "tag", tag, local_tag], check=True)
            print(f"Tagged {tag} -> {local_tag}", flush=True)
            return local_tag
    raise SystemExit(
        f"Failed to pull GHCR image ({', '.join(candidates)}).\n"
        "You can build locally instead with: ./bench image build"
    )


def cmd_doctor(_args):
    sys_name = platform.system()
    machine = platform.machine()
    py = platform.python_version()
    cpus = os.cpu_count() or 0
    disk = shutil.disk_usage(ROOT)
    docker_bin = shutil.which("docker")
    docker_ok = False
    if docker_bin:
        docker_ok = subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL).returncode == 0
    local_img = docker_has_image(LOCAL_FULL)
    ghcr_img = docker_has_image(f"{GHCR_REPO}:full")

    mem_bytes = None
    v3_ok = None
    if sys_name == "Linux" and Path("/proc/meminfo").exists():
        mem_bytes = int(Path("/proc/meminfo").read_text().splitlines()[0].split()[1]) * 1024
        cpuinfo = Path("/proc/cpuinfo").read_text().splitlines()
        flag_sets = [set(l.split(":")[1].split()) for l in cpuinfo if l.startswith("flags")]
        if flag_sets:
            common = set.intersection(*flag_sets)
            v3_ok = V3_FLAGS.issubset(common) and bool(common & {"abm", "lzcnt"})

    recipe = recipe_sha256()[:12]
    print("lang-speed-bench doctor")
    print(f"  OS / Arch       : {sys_name} / {machine}")
    print(f"  Python          : {py} ({'ok' if sys.version_info >= (3, 11) else 'need >= 3.11'})")
    print(f"  CPUs            : {cpus} (published run requires >= 8 native x86-64-v3 cores)")
    if mem_bytes is not None:
        print(f"  RAM             : {mem_bytes / GIB:.1f} GiB (published run requires >= 15 GiB)")
    if v3_ok is not None:
        print(f"  x86-64-v3       : {'yes' if v3_ok else 'NO (required for native timing)'}")
    print(f"  Disk (repo)     : {disk.free / GIB:.1f} GiB free / {disk.total / GIB:.1f} GiB total")
    print(f"  Docker          : {'ready' if docker_ok else ('installed, daemon stopped' if docker_bin else 'not found')}")
    print(f"  Frozen recipe   : {recipe}")
    print(f"  Image (local)   : {'present' if local_img else 'missing'} ({LOCAL_FULL})")
    print(f"  Image (GHCR)    : {'present' if ghcr_img else 'not pulled'} ({GHCR_REPO}:full)")
    print()
    can_verify = sys.version_info >= (3, 11)
    can_dev = docker_ok and machine in ("x86_64", "AMD64")
    can_pub = (sys_name == "Linux" and machine == "x86_64" and bool(v3_ok) and docker_ok
               and cpus >= 8 and (mem_bytes or 0) >= 15 * GIB
               and disk.total >= 60 * GIB and disk.free >= 8 * GIB)
    print("Capabilities:")
    print(f"  ./bench verify    : {'READY' if can_verify else 'BLOCKED (need Python 3.11+)'}")
    print(f"  ./bench dev       : {'READY' if can_dev else 'NEEDS native x86_64 Linux + Docker (avoid emulation for timing)'}")
    print(f"  ./bench run       : {'READY' if can_pub else 'NEEDS native x86-64-v3 Linux host (8+ CPUs, 16 GiB RAM, 64 GiB disk, Docker)'}")
    if docker_ok and not (local_img or ghcr_img):
        print("\nNext step: ./bench image pull   (or ./bench image build)")


def cmd_verify(args):
    run_dir = args.run or LATEST_RUN
    verify_receipt(run_dir, git=not args.no_git)


def cmd_summary(args):
    run_dir = args.run or LATEST_RUN
    if args.json:
        with redirect_stdout(sys.stderr):
            env, summary = verify_receipt(run_dir, git=args.git)
    else:
        env, summary = verify_receipt(run_dir, git=args.git)
    names = env.get("columns", sorted(env["builds"]))
    common = env.get("comparison") == report.RUNTIME
    rows = report.workload_summary(summary, names, common=common)
    if args.json:
        print(json.dumps(rows, indent=2))
        return
    print(f"Balanced {len(rows)}-workload summary — {run_dir.name} ({env['revision'][:7]}, {summary['rounds']} rounds)")
    coverage = "cases unflagged for every build" if common else "each build's unflagged cases"
    print(f"Geometric mean vs C++ 1.00x over {coverage}; s/t = scored/total cases.\n")
    header = f"| {'Workload':<10} | {'s/t' if common else 'Cases':>5} | " + " | ".join(f"{n:>13}" for n in names) + " |"
    sep = "|" + "-" * 12 + "|" + "-" * 7 + "|" + "|".join("-" * 15 for _ in names) + "|"
    print(header)
    print(sep)
    for row in rows:
        cells = []
        for n in names:
            v = row["variants"][n]
            if v["geomean"] is None:
                cells.append(f"{'withheld':>13}")
            elif common or v["flagged"] == 0:
                cells.append(f"{v['geomean']:>12.2f}×")
            else:
                label = f"{v['geomean']:.2f}× ({v['scored']}/{v['total']})"
                cells.append(f"{label:>13}")
        count = f"{len(row['common_cases'])}/{row['total_cases']}" if common else row["total_cases"]
        print(f"| {row['workload']:<10} | {count:>5} | " + " | ".join(cells) + " |")


def cmd_image(args):
    if args.action == "pull":
        pull_image(args.layer)
    elif args.action == "build":
        if not shutil.which("docker"):
            raise SystemExit("docker is not installed or not in PATH")
        cmd = ["docker", "build", "--platform", "linux/amd64"]
        subprocess.run([*cmd, "-f", "env/Dockerfile", "-t", "lang-speed-bench:v1", "."],
                       cwd=ROOT, check=True)
        if not args.base_only:
            subprocess.run([*cmd, "-f", "env/extras.Dockerfile", "-t", LOCAL_FULL, "."],
                           cwd=ROOT, check=True)
    else:
        raise SystemExit(f"unknown image action: {args.action}")


def cmd_dev(args):
    out = (args.out or Path(f"out-dev-{time.strftime('%Y%m%d-%H%M%S')}")).resolve()
    if out.exists():
        raise SystemExit(f"Destination exists: {out}")
    rev = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()
    dirty = subprocess.run(["git", "diff", "--quiet"], cwd=ROOT).returncode != 0
    rev_label = f"{rev}-dirty" if dirty else rev
    workloads = args.workloads or ["mini-wasm"]
    run_args = [
        "python3", "-Bu", "harness/run_all.py",
        "--dev", "--revision", rev_label,
        "--rounds", str(args.rounds),
        "--warmups", str(args.warmups),
        "--workloads", *workloads,
    ]
    if args.variants:
        run_args.extend(["--variants", *args.variants])
    if args.runtimes:
        run_args.append("--runtimes")
    for pat in args.cases:
        run_args.extend(["--case", pat])
    if args.skip_checks:
        run_args.append("--skip-checks")
    if args.with_perf:
        run_args.append("--with-perf")

    if args.native:
        subprocess.run([*run_args, "--out", str(out)], cwd=ROOT, check=True)
    else:
        extended = args.runtimes or bool(set(args.variants or ()) & RUNTIMES.keys())
        image = resolve_image(args.image, pull=args.pull, runtimes=extended)
        container = None
        try:
            create_cmd = [
                "docker", "create", "--platform", "linux/amd64", "--network", "none",
                "--env", "LANGBENCH_NETWORK=offline",
                "--workdir", "/workspace",
                image, *run_args, "--out", "/workspace/out",
            ]
            container = subprocess.check_output(create_cmd, text=True).strip()
            tar_cmd = [
                "tar", "-C", str(ROOT),
                "--exclude=.git", "--exclude=results", "--exclude=out*", "--exclude=__pycache__",
                "-cf", "-", ".",
            ]
            tar_proc = subprocess.Popen(tar_cmd, stdout=subprocess.PIPE)
            cp_proc = subprocess.run(["docker", "cp", "-", f"{container}:/workspace"],
                                     stdin=tar_proc.stdout, check=True)
            tar_proc.stdout.close()
            if tar_proc.wait() != 0 or cp_proc.returncode != 0:
                raise SystemExit("failed to stage working tree into dev container")
            subprocess.run(["docker", "start", "-a", container], check=True)
            out.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["docker", "cp", f"{container}:/workspace/out", str(out)], check=True)
        finally:
            if container:
                subprocess.run(["docker", "rm", "-f", container],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    report_path = out / "report.md"
    if report_path.exists():
        print("\n" + report_path.read_text())
    print(f"Dev receipt saved to: {out}")


def cmd_run(args):
    out = (args.out or Path(f"out-{time.strftime('%Y%m%d-%H%M%S')}")).resolve()
    env = dict(os.environ)
    allowed = (30, 50) if args.runtimes else (15, 25)
    if args.rounds is None:
        args.rounds = 30 if args.runtimes else 25
    if args.rounds not in allowed:
        raise SystemExit(f"expected {allowed[0]} or {allowed[1]} rounds for the selected matrix")
    env["LANGBENCH_RUNTIMES"] = "1" if args.runtimes else "0"
    if args.image:
        env["LANGBENCH_IMAGE"] = args.image
    elif args.pull:
        env["LANGBENCH_IMAGE"] = pull_image("full", runtimes=args.runtimes)
    cmd = [str(ROOT / "harness" / "sandbox_run.sh"), str(out), str(args.rounds), *args.workloads]
    subprocess.run(cmd, cwd=ROOT, env=env, check=True)


def cmd_reproduce(args):
    baseline = args.baseline or LATEST_RUN
    out = args.out or Path(f"repro-{time.strftime('%Y%m%d-%H%M%S')}")
    cmd = [sys.executable, "-B", str(ROOT / "harness" / "reproduce.py"), str(baseline), str(out)]
    if args.pull:
        cmd.append("--pull")
    subprocess.run(cmd, cwd=ROOT, check=True)


def cmd_export(args):
    run_dir = args.run or LATEST_RUN
    cmd = [sys.executable, "-B", str(ROOT / "harness" / "export.py"), "--table", args.table]
    if args.git:
        cmd.append("--git")
    cmd.append(str(run_dir))
    subprocess.run(cmd, cwd=ROOT, check=True)


def cmd_charts(args):
    from harness import charts
    run_dir = args.run or LATEST_RUN
    out_dir = args.out or (ROOT / "charts")
    for path in charts.render_all(run_dir, out_dir, git=args.git, check=args.check):
        print(path)


def cmd_test(_args):
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                   cwd=ROOT, check=True)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="./bench",
        description="Unified entrypoint for lang-speed-bench (Aligned Native).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="check host OS/CPU/RAM/Docker/image readiness")
    p_doc.set_defaults(func=cmd_doctor)

    p_ver = sub.add_parser("verify", help="replay and verify a published receipt (no compiler needed)")
    p_ver.add_argument("run", nargs="?", type=Path, help=f"receipt dir (default: {LATEST_RUN.relative_to(ROOT)})")
    p_ver.add_argument("--no-git", action="store_true", help="skip Git commit provenance verification")
    p_ver.set_defaults(func=cmd_verify)

    p_sum = sub.add_parser("summary", help="print a verified summary by workload")
    p_sum.add_argument("run", nargs="?", type=Path, help=f"receipt dir (default: {LATEST_RUN.relative_to(ROOT)})")
    p_sum.add_argument("--git", action="store_true", help="also verify Git provenance")
    p_sum.add_argument("--json", action="store_true", help="emit JSON instead of Markdown table")
    p_sum.set_defaults(func=cmd_summary)

    p_img = sub.add_parser("image", help="pull prebuilt GHCR image or build Docker layers locally")
    p_img.add_argument("action", choices=("pull", "build"))
    p_img.add_argument("--layer", choices=("full", "base"), default="full", help="layer to pull from GHCR")
    p_img.add_argument("--base-only", action="store_true", help="only build env/Dockerfile (skip extras)")
    p_img.set_defaults(func=cmd_image)

    p_dev = sub.add_parser("dev", help="fast unscored local iteration (works on <8 CPUs & dirty working tree)")
    p_dev.add_argument("workloads", nargs="*", choices=[*WORKLOADS, []], default=[],
                       help="workload(s) to run (default: mini-wasm)")
    p_dev.add_argument("--rounds", type=int, default=1, help="measured rounds per case (default: 1)")
    p_dev.add_argument("--warmups", type=int, default=0, help="discarded warmup rounds (default: 0)")
    p_dev.add_argument("--variants", nargs="+", help="e.g. --variants cpp go java js js-bun js-bun-aot")
    p_dev.add_argument("--runtimes", action="store_true", help="include all five runtime variants")
    p_dev.add_argument("--case", dest="cases", action="append", default=[],
                       help="substring filter for case names (repeatable)")
    p_dev.add_argument("--skip-checks", action="store_true", help="skip oracle checks for fast inner loop")
    p_dev.add_argument("--with-perf", action="store_true", help="collect perf counters in dev mode")
    p_dev.add_argument("--out", type=Path, help="output directory")
    p_dev.add_argument("--image", help="explicit Docker image tag/ID")
    p_dev.add_argument("--pull", action="store_true", help="pull the matching runtime image or a missing native image")
    p_dev.add_argument("--native", action="store_true", help="run directly on host without Docker")
    p_dev.set_defaults(func=cmd_dev)

    p_run = sub.add_parser("run", help="strict offline benchmark of committed HEAD (published contract)")
    p_run.add_argument("workloads", nargs="*", choices=[*WORKLOADS, []], default=[],
                       help="optional subset of workloads (default: all 10)")
    p_run.add_argument("--runtimes", action="store_true", help="compare all ten builds with runtime-v1")
    p_run.add_argument("--rounds", type=int, help="15 or 25 (default); with --runtimes: 30 (default) or 50")
    p_run.add_argument("--out", type=Path, help="output directory")
    p_run.add_argument("--image", help="explicit Docker image tag/ID")
    p_run.add_argument("--pull", action="store_true", help="pull GHCR image before running")
    p_run.set_defaults(func=cmd_run)

    p_rep = sub.add_parser("reproduce", help="reproduce a published receipt from its exact Git revision")
    p_rep.add_argument("baseline", nargs="?", type=Path, help=f"receipt dir (default: {LATEST_RUN.relative_to(ROOT)})")
    p_rep.add_argument("out", nargs="?", type=Path, help="destination directory")
    p_rep.add_argument("--pull", action="store_true", help="pull prebuilt GHCR image instead of rebuilding")
    p_rep.set_defaults(func=cmd_reproduce)

    p_exp = sub.add_parser("export", help="export verified receipts to CSV")
    p_exp.add_argument("run", nargs="?", type=Path, help=f"receipt dir (default: {LATEST_RUN.relative_to(ROOT)})")
    p_exp.add_argument("--table", choices=("cases", "builds", "symbols", "rotations"), default="cases")
    p_exp.add_argument("--git", action="store_true", help="also verify Git provenance")
    p_exp.set_defaults(func=cmd_export)

    p_cht = sub.add_parser("charts", help="generate or check SVG bar charts from verified receipts")
    p_cht.add_argument("run", nargs="?", type=Path, help=f"receipt dir (default: {LATEST_RUN.relative_to(ROOT)})")
    p_cht.add_argument("--out", type=Path, help="output directory (default: charts/)")
    p_cht.add_argument("--git", action="store_true", help="also verify Git provenance")
    p_cht.add_argument("--check", action="store_true", help="fail if committed SVG charts are stale")
    p_cht.set_defaults(func=cmd_charts)

    p_tst = sub.add_parser("test", help="run the harness unit test suite")
    p_tst.set_defaults(func=cmd_test)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    # argparse with nargs="*" and choices=[..., []] yields [] when omitted.
    if hasattr(args, "workloads") and args.workloads == []:
        args.workloads = []
    args.func(args)


if __name__ == "__main__":
    main()
