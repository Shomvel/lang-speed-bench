#!/usr/bin/env python3
"""Rebuild and run the exact revision and schedule behind one verified receipt."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness.verify_results import verify
from harness.build_contract import checked_plans
from harness.report import PAIRED, RUNTIME
from harness.runtime_contract import image_tag


def image_for(revision, workloads, *, runtimes=False):
    # Feed Docker the committed files, not an unrelated or dirty checkout.
    context = subprocess.check_output(
        ["git", "archive", revision, ".dockerignore", "env", "harness", "workloads"], cwd=ROOT)
    base = "lang-speed-bench:" + revision + "-base"
    image = base
    cmd = ["docker", "build", "--platform", "linux/amd64"]
    subprocess.run([*cmd, "-f", "env/Dockerfile", "-t", base, "-"], input=context, check=True)
    if runtimes or set(workloads) - {"zlib", "jq", "http"}:
        image = "lang-speed-bench:" + revision + "-full"
        subprocess.run([*cmd, "--build-arg", "BASE=" + base, "-f", "env/extras.Dockerfile",
                        "-t", image, "-"], input=context, check=True)
    return subprocess.check_output(["docker", "image", "inspect", "-f", "{{.Id}}", image],
                                   text=True).strip()


def contract(receipt):
    # Exclude ephemeral paths, nondeterministic worker connection assignment,
    # binary identities, host and timing observations. A different speed is
    # not a failure to reproduce the experiment.
    fixed = {k: receipt.get(k) for k in (
        "revision", "sources", "tools", "tool_lock_sha256", "image_recipe_sha256", "inputs",
        "rounds", "warmups", "columns", "workloads", "case_order", "comparison",
        "runtimes", "runtime_lock_sha256")}
    client = receipt.get("latency_client", {})
    fixed["load"] = {k: client.get(k) for k in ("cases", "throughput_ns", "samples", "bucket_ns",
                                               "warmup_batches_per_connection", "client_cpus")}
    fixed["builds"] = (checked_plans(receipt) if receipt.get("comparison") in PAIRED else
                       {k: v["safety"] for k, v in receipt["builds"].items()})
    fixed["checks"] = [{k: v for k, v in check.items() if k != "variants"}
                       for check in receipt["checks"]]
    return fixed


DEFAULT_GHCR = "ghcr.io/shomvel/lang-speed-bench"


def pull_image(baseline, workloads):
    recipe = baseline.get("image_recipe_sha256", "")
    layer = "full" if baseline.get("runtimes") or set(workloads) - {"zlib", "jq", "http"} else "base"
    candidates = ([f"{DEFAULT_GHCR}:{layer}-recipe-{recipe[:12]}"] if recipe else []) + [
        f"{DEFAULT_GHCR}:{layer}"
    ]
    if baseline.get("runtimes"):
        candidates = [f"{DEFAULT_GHCR}:{image_tag(recipe, baseline['runtime_lock_sha256'])}"]
    for tag in candidates:
        if subprocess.run(["docker", "pull", "--platform", "linux/amd64", tag]).returncode == 0:
            return subprocess.check_output(
                ["docker", "image", "inspect", "-f", "{{.Id}}", tag], text=True
            ).strip()
    raise RuntimeError(f"failed to pull prebuilt GHCR image ({', '.join(candidates)}); retry without --pull to build locally")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="receipt directory for a trusted commit in this clone")
    parser.add_argument("output", type=Path, help="new directory for the independent run")
    parser.add_argument("--pull", action="store_true",
                        help="pull the prebuilt GHCR image instead of building Dockerfiles locally")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output already exists")
    baseline, _ = verify(args.baseline, git=True)
    revision = baseline["revision"]
    workloads = baseline.get("workloads") or list(dict.fromkeys(c["workload"] for c in baseline["checks"]))
    runtimes = baseline.get("comparison") == RUNTIME
    env = dict(os.environ, LANGBENCH_REVISION=revision, LANGBENCH_RUNTIMES="1" if runtimes else "0")
    if not (env.get("LANGBENCH_ADAPTER") or env.get("LANGBENCH_IMAGE")):
        if args.pull or os.environ.get("LANGBENCH_PULL") == "1":
            env["LANGBENCH_IMAGE"] = pull_image(baseline, workloads)
        else:
            env["LANGBENCH_IMAGE"] = image_for(revision, workloads, runtimes=runtimes)
    subprocess.run([ROOT / "harness/sandbox_run.sh", args.output.resolve(),
                    str(baseline["rounds"]), *workloads], cwd=ROOT, env=env, check=True)
    current, _ = verify(args.output, revision, baseline["rounds"], git=True)
    expected, actual = contract(baseline), contract(current)
    drift = [k for k in expected if expected[k] != actual[k]]
    if drift:
        raise ValueError(f"experiment differs from baseline: {drift}")
    print("Verified the original inputs, tools, build matrix, schedule and oracle outputs.")


if __name__ == "__main__":
    main()
