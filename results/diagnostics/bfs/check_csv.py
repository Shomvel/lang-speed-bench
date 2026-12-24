"""Replay the public BFS lifecycle table with Python 3, no Linux or network needed."""
import csv
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parent
meta = json.loads((ROOT / "verification.json").read_bytes())


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def words(xs):
    return struct.pack(f"<{len(xs)}I", *xs)


def custom_graph(name, record):
    # The two artificial graphs have closed-form histograms independent of BFS.
    roots = record["root_sequence"] * record["sequence_repeats"]
    path = name == "path-repeat.csr"
    if path:
        assert roots == [0, 1023, 512, 0, 1024, 256, 1023, 0]
        adjacency = [[v for v in (i - 1, i + 1) if 0 <= v < 1024] for i in range(1024)] + [[]]
    else:
        assert name == "star64.csr" and roots == [0, 2049, 1, 2048] * 16
        adjacency = [list(range(1, 2049))] + [[0]] * 2048 + [[]]
    offsets = [0]
    edges = []
    for group in adjacency:
        edges.extend(group)
        offsets.append(len(edges))
    graph = b"BFS1" + words([len(adjacency), len(edges), len(roots), *roots, *offsets, *edges])
    assert sha(graph) == record["input_sha256"] and len(graph) == record["bytes"]
    output = bytearray()
    for root in roots:
        if root == len(adjacency) - 1:
            counts = [1]
        elif path:
            counts = [1] + [int(d <= root) + int(d <= 1023 - root)
                            for d in range(1, max(root, 1023 - root) + 1)]
        else:
            counts = [1, 2048] if root == 0 else [1, 1, 2047]
        output.extend(words([root, len(adjacency) - sum(counts), len(counts), *counts]))
    return output


def check_events(row):
    alive = set()
    created = peak = 0
    for item in row["trace"].split():
        ordinal = int(item[1:])
        if item[0] == "C":
            created += 1
            assert ordinal == created
            alive.add(ordinal)
            peak = max(peak, len(alive))
        else:
            assert item[0] == "E" and ordinal in alive
            alive.remove(ordinal)
    assert not alive and int(row["lost"]) == 0
    assert created == int(row["created"]) == int(row["exited"]) == int(row["created_by_leader"])
    assert peak == int(row["peak_helpers"])
    return created, peak


assert __debug__ and meta["revision"] == "43316d3d789d64cadabe8f345751bb1e6c438ffc"
assert check_events(meta["control"]) == (6, 3)
assert meta["command_exit"] == 0 and meta["guest"]["removed_code"] == 404
file = ROOT / "workers.csv"
assert sha(file.read_bytes()) == meta["csv_sha256"]
with file.open(newline="") as stream:
    rows = list(csv.DictReader(stream))
graphs = ["rmat20.csr", "path-repeat.csr", "star64.csr"]
names = ["blood", "cpp", "rust", "zig-fast", "zig-safe"]
modes = ["1t", "4t", "4tx8"]
assert sorted(meta["builds"]) == names and meta["fifo_gates_per_build"] == 7
assert [(r["graph"], r["mode"], r["variant"]) for r in rows] == [
    (g, m, n) for g in graphs for m in modes for n in names]
outputs = {}
for name in graphs:
    record = meta["graphs"][name]
    if name == "rmat20.csr":
        output = bytes.fromhex(record["output_per_pass"])
        assert sha(output) == "5b4cd30ef82bb59d9dff9da53bf921be03e3808f4234318d7310736fe236306f"
        assert record["input_sha256"] == "ead3c195bad9e4d9dcd99a1d3ebafdc140eae1b0ca30aaf27589f983eecd4c3a"
    else:
        output = custom_graph(name, record)
    assert sha(output) == record["sha256"]
    outputs[name] = output

scans = starts = blood_all_advanced = 0
for i, row in enumerate(rows, 1):
    g, m, v = (row[k] for k in ("graph", "mode", "variant"))
    assert int(row["index"]) == i and int(row["lanes"]) == int(m[0])
    passes = 8 if m == "4tx8" else 1
    assert int(row["passes"]) == passes
    roots, levels = {"rmat20.csr": (4, 25), "path-repeat.csr": (8, 6402), "star64.csr": (64, 144)}[g]
    assert int(row["root_visits"]) == roots * passes and int(row["levels"]) == levels * passes
    expected = outputs[g] * passes
    assert row["output_sha256"] == sha(expected) and int(row["output_bytes"]) == len(expected)
    created, peak = check_events(row)
    assert created == peak == (0 if m == "1t" else 4 if v == "blood" else 3)
    assert int(row["sampled_peak"]) == peak + 1 and int(row["mask_mismatch"]) == 0
    starts += created
    scans += int(row["scans"])
    full = int(row["full_scans"])
    assert 1 <= full <= int(row["scans"])
    times = list(map(int, row["team_sched_ns"].split()))
    advances = list(map(int, row["team_advances"].split()))
    active = int(row["peak_advancing"])
    if full == 1:
        assert not times and not advances and active == 0
        continue
    assert len(times) == len(advances) == peak + 1
    assert all(t >= 0 and 0 <= a < full and (t > 0) == (a > 0) for t, a in zip(times, advances))
    assert 0 <= active <= sum(x > 0 for x in advances) and sum(advances) <= (full - 1) * active
    if v == "blood" and m != "1t":
        blood_all_advanced += active == 5
        print(f"{g} {m}: {full} full scans, first helper CPU share {times[1] / sum(times):.3%}")
assert (starts, scans, blood_all_advanced) == (96, 9605, 5)
print("Verified 45 rows, 96 helper lifetimes, task counts and ordered histogram hashes.")
print("This checks the public table, not the original kernel recording or thread roles.")
