"""Linux process accounting. Profiling runs outside the timing loop."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time


def hwm(pid):
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1])
    except (FileNotFoundError, ProcessLookupError):
        pass
    return 0


def watch(processes, stop, peaks):
    while not stop.is_set():
        for i, proc in enumerate(processes):
            peaks[i] = max(peaks[i], hwm(proc.pid))
        stop.wait(.005)


def reap(proc):
    _, status, ru = os.wait4(proc.pid, 0)
    proc.returncode = os.waitstatus_to_exitcode(status)
    return dict(user_s=ru.ru_utime, system_s=ru.ru_stime, maxrss_kib=ru.ru_maxrss,
                minor_faults=ru.ru_minflt, major_faults=ru.ru_majflt,
                voluntary_switches=ru.ru_nvcsw, involuntary_switches=ru.ru_nivcsw)


def totals(rows):
    return {key: sum(r[key] for r in rows) for key in rows[0]}


def terminate(processes):
    for proc in processes:
        if proc.returncode is None:
            proc.kill()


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


def sample(binary, case):
    procs, times = [], []
    commands = processes_for(binary, case)
    directory = (case.get("shards") or case["paths"])[0].parent
    peaks = [0] * len(commands)
    done = threading.Event()
    observer = threading.Thread(target=watch, args=(procs, done, peaks))
    timer = threading.Timer(300, terminate, [procs])
    with tempfile.TemporaryFile() as stderr:
        timer.start()
        observer.start()
        try:
            start = time.monotonic_ns()
            for cmd in commands:
                procs.append(subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=stderr, cwd=directory))
            for proc in procs:
                times.append(reap(proc))
            elapsed = (time.monotonic_ns() - start) / 1e9
        finally:
            done.set()
            timer.cancel()
            terminate(procs)
            for proc in procs:
                proc.wait()
            observer.join()
            timer.join()
        stderr.seek(0)
        errors = stderr.read(1024)
        if errors or any(p.returncode for p in procs):
            raise RuntimeError(f"{commands}: {[p.returncode for p in procs]} {errors!r}")
    return dict(wall_s=elapsed, vmhwm_kib=sum(peaks), worker_peaks_kib=peaks,
                **totals(times))


def profile(binary, case, events):
    """Count whole invocations separately; never profile a timed sample."""
    if not events:
        return None
    directory = (case.get("shards") or case["paths"])[0].parent

    def count(cmd):
        with tempfile.TemporaryFile() as output:
            profile_cmd = ["perf", "stat", "-x,", "--log-fd", str(output.fileno()),
                           "-e", ",".join(events), "--", *cmd]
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
