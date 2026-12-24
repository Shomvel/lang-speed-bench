"""Verify the public BFS phase records and summarize repeated-pass faults."""
import csv
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import struct

HERE = Path(__file__).resolve().parent


def check(ok, what):
    if not ok:
        raise ValueError(what)


def read(file, digest):
    data = (HERE / file).read_bytes()
    check(sha256(data).hexdigest() == digest, file)
    return data


def main():
    meta = json.loads((HERE / "collection.json").read_bytes())
    read("observer.patch", meta["patch_sha256"])
    data = read("release.csv", meta["separate_release_check"]["samples_sha256"])
    samples = {}
    for row in csv.DictReader(data.decode().splitlines()):
        key = row["label"], int(row["round"]), row["mode"]
        check(key not in samples and int(row["major_faults"]) == 0, key)
        samples[key] = int(row["minor_faults"])
    check(len(samples) == 84, "release matrix")
    for name in sorted(meta["separate_release_check"]["elf_sha256"]):
        diffs = [(samples[name, i, "1tx8"] - samples[name, i, "1t"]) / 7 for i in range(4)]
        print(f"{name}: {median(diffs):,.1f} minor faults per extra pass")

    data = read("events.csv", meta["events_sha256"])
    rows = defaultdict(list)
    for row in csv.DictReader(data.decode().splitlines()):
        values = {k: int(row[k]) for k in meta["fields"]}
        rows[row["mode"], int(row["position"])].append(values)
    stages = Counter()
    totals = defaultdict(Counter)
    contractions = []
    for run in meta["runs"]:
        key = run["mode"], run["position"]
        seq = rows.pop(key, [])
        check(len(seq) == run["events"] and run["exit"] == 0, key)
        check(run["output_sha256"] == meta["oracles"][run["mode"]]["output_sha256"], key)
        blob = b"".join(struct.pack("<16q", *r.values()) for r in seq)
        check(sha256(blob).hexdigest() == run["trace_sha256"], key)
        for prev, row in zip(seq, seq[1:]):
            if not row["pass"]:
                continue
            phase = meta["stages"][row["stage"]]
            root = (1, 2, 3, 5)[row["root"]]
            faults = row["minor"] - prev["minor"]
            stages[phase] += faults
            totals[key, row["pass"]][root] += faults
            change = row["brk_change"] - prev["brk_change"]
            check(row["major"] == prev["major"] and row["hblkhd"] == prev["hblkhd"], phase)
            check(change == row["arena"] - prev["arena"], phase)
            if phase == "released":
                check(meta["stages"][prev["stage"]] == "merged" and row["layer"] == prev["layer"] + 1, phase)
                if change < 0:
                    contractions.append((root, prev["layer"], prev["batch"], prev["capacity"], -change))
    check(not rows and len(totals) == 14 and all(len(counts) == 4 for counts in totals.values()), "coverage")
    print("Repeated-pass faults by phase:", dict(stages))
    for root in (1, 2, 3, 5):
        print(f"Root {root}: median {median(counts[root] for counts in totals.values()):g}")
    print("Heap contractions (root, expansion, batch size, capacity):",
          Counter(r[:4] for r in contractions))
    changes = [r[-1] for r in contractions]
    print(f"Released {min(changes):,} to {max(changes):,} bytes per contraction")


if __name__ == "__main__":
    main()
