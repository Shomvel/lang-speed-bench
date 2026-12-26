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


TIMED_SINGLE = {
    ("access.ndjson", "name"),
    ("access.ndjson", "compact"),
}


def check(root, scratch, gate):
    cases = []
    batch_files = [*DOCUMENTS, "entries.json"]
    batch_outputs = {}
    for file in ["access.ndjson", "mixed.ndjson", "entries.json", *DOCUMENTS]:
        path = root / "jq" / file
        shards = split(path, scratch) if file.endswith(".ndjson") else []
        modes = ["name", "select", "compact"] if shards else ["compact"]
        if file == "entries.json":
            modes.append("entries")
        for mode in modes:
            output = oracle(mode, path)
            if mode == "compact" and file in batch_files:
                batch_outputs[file] = output
            name = f"jq/{path.stem}/{mode}"
            gate("jq", mode, [path], output)
            timed = (file, mode) in TIMED_SINGLE
            if timed:
                cases.append(dict(name=name + "/1t", slug="jq", cores=1, mode=mode, paths=[path]))
            if shards:
                gate("jq", mode, [path], output, cores=4, shards=shards)
                if timed:
                    cases.append(dict(name=name + "/4t", slug="jq", cores=4, mode=mode,
                                      paths=[path], shards=shards))
    batch_paths = [root / "jq" / f for f in batch_files]
    batch_expected = b"".join(batch_outputs[f] for f in batch_files)
    gate("jq", "compact", batch_paths, batch_expected)
    cases.append(dict(name="jq/corpus-batch/compact/1t", slug="jq", cores=1, mode="compact",
                      paths=batch_paths))
    edge = scratch / "edges.json"
    edge.write_bytes(b"[" * 256 + b"0" + b"]" * 256 + b'\n{"a":[false,{},[],null],"\\u0062":"\\/\\uD834\\uDD1E"}\n')
    gate("jq", "compact", [edge], oracle("compact", edge))
    # Outgrow both the small tape and the length-based hint while nested.
    # The next records must not see any retained indexes or decoded bytes.
    dense = scratch / "dense.json"
    dense.write_bytes(b'{"x":[[0' + b",0" * 8192 + b'],"\\u0061"]}\n[{}]\n"\\u0062"\n')
    gate("jq", "compact", [dense], oracle("compact", dense))
    keys = scratch / "keys.ndjson"
    keys.write_bytes(
        b'{"users":[],"used":false,"\\u0075ser":{"names":[],"na\\u006de":"Ada","id":7},'
        b'"statuses":[500],"statuz":200,"\\u0073tatus":400,"path":"/a","ms":3}\n'
        b'{"user":{"nam":"skip"},"status":399}\n{"status":500}\n'
    )
    for mode in ("name", "select"):
        gate("jq", mode, [keys], oracle(mode, keys))
    # jq prints <skipped: too deep> beyond 256 levels. The already compact
    # boundary fixture has a known byte-for-byte result independent of jq.
    boundary = scratch / "depth512.json"
    nested = b"[" * 512 + b"0" + b"]" * 512 + b"\n"
    boundary.write_bytes(nested + b'{"a":[]}\n' + nested)
    gate("jq", "compact", [boundary], boundary.read_bytes())
    for i, data in enumerate([b'["\\ud800"]', b'"\xc0\x80"', b"[0,]", b'{"k" 1}', b"01",
                              b'"\\uDFFF"', b"trueX", b"1.2e+", nested + b"[" * 513 + b"0" + b"]" * 513]):
        path = scratch / f"bad-{i}.json"
        path.write_bytes(data)
        gate("jq", "compact", [path], None)
    return cases
