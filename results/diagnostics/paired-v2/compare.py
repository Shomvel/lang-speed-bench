"""Replay one unscored, mirrored A/B experiment. Write descriptive per-build changes."""
import csv
import hashlib
import json
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from harness.oracles.http import CASES, parse_throughput, percentile, request, response
from harness.report import POLICY, at_least
from harness.verify_results import verify_sample


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def inputs(meta):
    """Check file identities and reconstruct both HTTP message sizes."""
    web = {item["name"]: item for item in CASES}
    for case, item in meta["matched_inputs"].items():
        if case not in web:
            slug = case.split("/")[0]
            require(slug == item["workload"], case)
            require(item["paths_sha256"] == [meta["input_sha256"][slug + "/" + f]
                                            for f in item["files"]], case)
            require(len(item.get("shards_sha256", [])) == (4 if slug == "jq" and item["cores"] == 4 else 0),
                    case)
            continue
        config = web.pop(case)
        require(all(item[k] == v for k, v in config.items() if k not in ("name", "slug")), case)
        for key, make in [("request", request), ("response", response)]:
            for prefix, size in [("", item["latency_pipeline"]), ("throughput_", item["pipeline"])]:
                digest = hashlib.sha256(make(item["route"]) * size).hexdigest()
                require(digest == item[prefix + key + "_sha256"], case)
    require(not web, "incomplete HTTP cases")


def load():
    meta = json.loads((HERE / "collection.json").read_bytes())
    inputs(meta)
    files = {}
    for name in ("samples.jsonl", "profiles.csv"):
        files[name] = (HERE / name).read_bytes()
        require(hashlib.sha256(files[name]).hexdigest() == meta["export_sha256"][name], name)
    rows = [json.loads(line) for line in files["samples.jsonl"].splitlines()]
    profiles = {}
    for row in csv.DictReader(files["profiles.csv"].decode().splitlines()):
        key = (row["case"], row["variant"], row["side"])
        require(key not in profiles, key)
        item = meta["matched_inputs"][row["case"]]
        requests = drain = None
        if row["case"].startswith("http/"):
            requests, drain = int(row["profile_requests"]), int(row["drained_requests"])
            load = parse_throughput(row["throughput"] + "\n", item)
            require(drain == load["drained_requests"] and requests == load["requests"] + drain, key)
        else:
            require(not row["profile_requests"] and not row["drained_requests"] and not row["throughput"], key)
        counters = {e: int(row[e]) for e in meta["perf_supported"]}
        require(min(counters.values()) >= 0, key)
        profiles[key] = {k: n / requests if requests else n for k, n in counters.items()}
    require(len(rows) == 1440 and len(profiles) == 360, "incomplete observations")
    return meta, rows, profiles


def changes(meta, rows, profiles):
    variants = meta["variants"]
    cases = meta["cases"]
    require(len(set(cases)) == len(cases) == 36 and set(cases) == set(meta["matched_inputs"]), "cases")
    require(variants == ["blood", "cpp", "rust", "zig-fast", "zig-safe"], "variants")
    for i, case in enumerate(cases):
        web = case.startswith("http/")
        item = meta["matched_inputs"][case]
        metric = "rps" if web else "wall_s"
        for j in range(5):
            variant = variants[(i + j) % 5]
            sides = ["base", "candidate"]
            start = (i * 5 + j) * 8
            block = rows[start:start + 8]
            fst = sides if (i + j) % 2 == 0 else sides[::-1]
            for phase, side in enumerate(fst + fst[::-1] + fst[::-1] + fst):
                row = block[phase]
                key = (case, variant, phase, side)
                require(tuple(row[k] for k in ("case", "variant", "phase", "side")) == key, key)
                verify_sample(row, item["cores"], POLICY)
                require(sum(row["worker_peaks_kib"]) == row["peak_rss_kib"], key)
                if web:
                    require(percentile(row["latency_100ns"]) == row["p99_us"], key)
                    load = parse_throughput(row["throughput"], item)
                    require(all(row[k] == v for k, v in load.items()), key)

            # Adjacent pairs always have one reading from each revision.
            pairs = [{r["side"]: r for r in block[p:p + 2]} for p in range(0, 8, 2)]
            shifts = [p["candidate"][metric] / p["base"][metric] - 1 for p in pairs]
            worst = 0
            for pair in pairs:
                for cpu, x in pair["base"]["probe_cpus_ns"].items():
                    y = pair["candidate"]["probe_cpus_ns"][cpu]
                    worst = max(worst, max(x, y) / min(x, y) - 1)
            times = [median(p[s][metric] for p in pairs) for s in sides]
            record = dict(case=case, variant=variant, metric=metric, base=times[0], candidate=times[1],
                          median_change=median(shifts), min_change=min(shifts), max_change=max(shifts),
                          reverses=min(shifts) < 0 < max(shifts), largest_probe_gap=worst,
                          probe_warning=at_least(worst, .08), startup_warning=not web and min(times) < .005)
            for s in sides:
                for field in ("user_s", "system_s", "peak_rss_kib", "minor_faults", "p99_us"):
                    record[s + "_" + field] = median(p[s][field] for p in pairs) if field in block[0] else None
                for event, value in profiles[case, variant, s].items():
                    record[s + "_" + event] = value
            yield record


def main():
    results = list(changes(*load()))
    out = csv.DictWriter(sys.stdout, fieldnames=list(results[0]), lineterminator="\n")
    out.writeheader()
    out.writerows(results)
    print(f"{len(results)} blocks;", *(f"{k}: {sum(r[k] for r in results)}"
          for k in ("reverses", "probe_warning", "startup_warning")), file=sys.stderr)


if __name__ == "__main__":
    main()
