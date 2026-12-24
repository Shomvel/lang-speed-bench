"""jq 1.7 reference over whole files; sharding never changes oracle semantics."""
import subprocess

from harness.datasets import DOCUMENTS

FILTERS = {
    "name": ["-r", ".user.name"],
    "select": ["-c", "select(.status >= 400) | {id:.user.id,path,ms}"],
    "compact": ["-c", "."],
    "entries": ["-c", "from_entries"],
}


def oracle(mode, path):
    job = subprocess.run(["jq", "-M", *FILTERS[mode], path], capture_output=True, check=True, timeout=120)
    if job.stderr:
        raise ValueError(f"jq diagnostic for {path}: {job.stderr[:300]!r}")
    return job.stdout


def split(path, scratch):
    raw = path.read_bytes()
    cuts = [0, *(raw.index(b"\n", len(raw) * i // 4) + 1 for i in range(1, 4)), len(raw)]
    parts = []
    for i, (a, b) in enumerate(zip(cuts, cuts[1:])):
        if b <= a:
            raise ValueError("expected four nonempty line ranges")
        part = scratch / f"{path.stem}-{i}.ndjson"
        part.write_bytes(raw[a:b])
        parts.append(part)
    return parts


def check(root, scratch, gate):
    cases = []
    for file in ["access.ndjson", "mixed.ndjson", "entries.json", *DOCUMENTS]:
        path = root / "jq" / file
        shards = split(path, scratch) if file.endswith(".ndjson") else []
        modes = ["name", "select", "compact"] if shards else ["compact"]
        if file == "entries.json":
            modes.append("entries")
        for mode in modes:
            output = oracle(mode, path)
            name = f"jq/{path.stem}/{mode}"
            gate("jq", mode, [path], output)
            cases.append(dict(name=name + "/1t", slug="jq", cores=1, mode=mode, paths=[path]))
            if shards:
                gate("jq", mode, [path], output, cores=4, shards=shards)
                cases.append(dict(name=name + "/4t", slug="jq", cores=4, mode=mode,
                                  paths=[path], shards=shards))
    edge = scratch / "edges.json"
    edge.write_bytes(b"[" * 256 + b"0" + b"]" * 256 + b'\n{"a":[false,{},[],null],"\\u0062":"\\/\\uD834\\uDD1E"}\n')
    gate("jq", "compact", [edge], oracle("compact", edge))
    # jq prints <skipped: too deep> beyond 256 levels. The already compact
    # boundary fixture has a known byte-for-byte result independent of jq.
    boundary = scratch / "depth512.json"
    boundary.write_bytes(b"[" * 512 + b"0" + b"]" * 512 + b"\n")
    gate("jq", "compact", [boundary], boundary.read_bytes())
    for i, data in enumerate([b'["\\ud800"]', b'"\xc0\x80"', b"[0,]", b'{"k" 1}', b"01",
                              b'"\\uDFFF"', b"trueX", b"1.2e+", b"[" * 513 + b"0" + b"]" * 513]):
        path = scratch / f"bad-{i}.json"
        path.write_bytes(data)
        gate("jq", "compact", [path], None)
    return cases
