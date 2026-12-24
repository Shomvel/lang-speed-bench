"""Linux process accounting. Profiling runs outside the timing loop."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile

from harness.build import digest
from harness import report

PROBE_RESULT = 0x8318eac34ad39d38


def hwm(pid):
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1])
    except (FileNotFoundError, ProcessLookupError):
        pass
    return 0


def reap(proc):
    _, status, ru = os.wait4(proc.pid, 0)
    proc.returncode = os.waitstatus_to_exitcode(status)
    return dict(user_s=ru.ru_utime, system_s=ru.ru_stime, maxrss_kib=ru.ru_maxrss,
                minor_faults=ru.ru_minflt, major_faults=ru.ru_majflt,
                voluntary_switches=ru.ru_nvcsw, involuntary_switches=ru.ru_nivcsw)


def totals(rows):
    return {key: sum(r[key] for r in rows) for key in rows[0]}


def pinned(binary, args, cpu, threads=1):
    return ["taskset", "-c", cpu, "env", "BLOOD_THREADS=" + str(threads), str(binary), *args]


def processes_for(binary, case):
    args = [case["slug"], case["mode"]]
    if case.get("shards"):
        return [pinned(binary, [*args, p.name], str(i)) for i, p in enumerate(case["shards"])]
    return [pinned(binary, args + [p.name for p in case["paths"]],
                   "0-3" if case["cores"] == 4 else "2", case["cores"])]


def parallel(fn, items):
    """Launch independent shards together and return results in input order."""
    if len(items) == 1:
        return [fn(items[0])]
    with ThreadPoolExecutor(len(items)) as pool:
        return list(pool.map(fn, items))


def prepare(scratch, cases):
    executable = scratch / "account"
    cmd = ["clang", "-std=c17", "-O2", "-Wall", "-Wextra", "-Werror",
           str(Path(__file__).with_name("account.c")), "-o", str(executable)]
    subprocess.run(cmd, timeout=60, check=True)
    for case in cases:
        case["account"] = executable
    return dict(command=cmd, sha256=digest(executable), clock="CLOCK_MONOTONIC",
                memory="sum of wait4 worker peaks; live VmHWM for HTTP")


def probe(executable, cpu=2):
    job = subprocess.run(["taskset", "-c", str(cpu), executable, "probe"], check=True,
                         timeout=5, capture_output=True)
    ns, result = map(int, job.stdout.split())
    if job.stderr or ns <= 0 or result != PROBE_RESULT:
        raise ValueError("invalid core speed sentinel")
    return ns


def probes(case):
    cpus = [2] if case["cores"] == 1 else [0, 1, 2, 3]
    times = parallel(lambda cpu: probe(case["account"], cpu), cpus)
    return dict(probe_ns=median(times), probe_cpus_ns=dict(zip(map(str, cpus), times)))


def sample(binary, case):
    paths = case.get("shards") or case["paths"]
    mode = "shards" if case.get("shards") else ("threads" if case["cores"] == 4 else "serial")
    cmd = ["taskset", "-c", "4-7", case["account"], mode, binary, case["slug"], case["mode"],
           *(p.name for p in paths)]
    job = subprocess.run(cmd, cwd=paths[0].parent, timeout=300, capture_output=True)
    if job.returncode or job.stderr:
        raise RuntimeError(f"{cmd}: {job.returncode} {job.stderr[:1024]!r}")
    wall, *rows = job.stdout.splitlines()
    if len(rows) != (4 if mode == "shards" else 1):
        raise ValueError("incomplete process accounting")
    workers = []
    for row in rows:
        user, system, rss, minor, major, voluntary, involuntary = map(int, row.split())
        workers.append(dict(user_s=user / 1e6, system_s=system / 1e6, peak_rss_kib=rss,
                            minor_faults=minor, major_faults=major, voluntary_switches=voluntary,
                            involuntary_switches=involuntary))
    peaks = [worker["peak_rss_kib"] for worker in workers]
    return dict(wall_s=int(wall) / 1e9, worker_peaks_kib=peaks, **totals(workers))


def bfs_diagnostics(bins, cases):
    """In a separate block, vary traversals per read without changing scored samples."""
    modes = {c["mode"]: c for c in cases}
    rows = []
    for i, variant, order in report.bfs_schedule(sorted(bins)):
        if i == 2:
            break
        for mode in order:
            sample(bins[variant], modes[mode])
    for i, variant, order in report.bfs_schedule(sorted(bins), report.BFS_ROUNDS):
        rows.append(dict(round=i, variant=variant, measurements=[
            dict(mode=mode, **sample(bins[variant], modes[mode]), **probes(modes[mode]))
            for mode in order]))
    return rows


def profile(binary, case, events):
    """Count whole invocations separately; never profile a timed sample."""
    if not events:
        return None
    directory = (case.get("shards") or case["paths"])[0].parent

    def count(cmd):
        with tempfile.TemporaryFile() as output:
            # Keep taskset and env outside the command being counted.
            split = cmd.index(str(binary))
            profile_cmd = [*cmd[:split], "perf", "stat", "-x,", "--log-fd", str(output.fileno()),
                           "-e", ",".join(events), "--", *cmd[split:]]
            proc = subprocess.run(profile_cmd, cwd=directory, timeout=300, pass_fds=(output.fileno(),),
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            output.seek(0)
            raw = output.read().decode()
            if proc.returncode or proc.stderr:
                raise RuntimeError(f"profiling failed: {proc.stderr} {raw}")
            got = {f[2].split(":")[0]: int(f[0]) for line in raw.splitlines()
                   if len(f := line.split(",")) > 2 and f[0].isdigit()}
            if not set(events).issubset(got):
                raise RuntimeError(f"PMU counters unavailable in profile: {raw}")
            return {event: got[event] for event in events}

    return totals(parallel(count, processes_for(binary, case)))
