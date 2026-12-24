"""Validate independent address-based disassembly supplements to historical runs."""
from collections import Counter
import hashlib


def verify(report, env, env_bytes):
    if (report["receipt_sha256"] != hashlib.sha256(env_bytes).hexdigest()
            or report["revision"] != env["revision"]
            or report["objdump_sha256"] != env["tools"]["objdump"]["sha256"]
            or report["builds"].keys() != env["builds"].keys()):
        raise ValueError("disassembly supplement belongs to a different run")
    for name, row in report["builds"].items():
        build = env["builds"][name]
        if row["sha256"] != build["sha256"] or row["rebuilt_sha256"] != build["sha256"]:
            raise ValueError(f"{name}: disassembly needs an identical executable")
        before = build["static"]
        groups = row["collisions"]
        ranges = []
        lost = []
        for spans in groups.values():
            if len(spans) < 2:
                raise ValueError(f"{name}: expected multiple code ranges")
            lost.extend(s[-1] for s in spans[:-1])
            for section, start, end, count in spans:
                lo, hi = int(start, 16), int(end, 16)
                if not 0 <= count <= hi - lo or section not in row["by_section"]:
                    raise ValueError(f"{name}: invalid code range")
                ranges.append((lo, hi))
        ranges.sort()
        if any(a[1] > b[0] for a, b in zip(ranges, ranges[1:])):
            raise ValueError(f"{name}: overlapping code ranges")
        if (row["recorded_instructions"] != before["instructions"]
                or row["repeated_names"] != len(groups)
                or row["overwritten_ranges"] != len(lost)
                or row["overwritten_instructions"] != sum(lost)
                or row["instructions"] != sum(row["by_section"].values())
                or row["instructions"] != before["instructions"] + sum(lost)):
            raise ValueError(f"{name}: disassembly totals disagree")
        old = {**before["by_workload"], "largest_symbols": before["largest_symbols"]}
        if old.keys() != row["selected"].keys():
            raise ValueError(f"{name}: missing disassembly groups")
        changes = {}
        ambiguous = {}
        for label, previous in old.items():
            selected = row["selected"][label]
            if Counter(previous.items()) != Counter((s[0], s[-1]) for s in selected):
                changes[label] = dict(recorded=previous, by_address=selected)
            repeated = previous.keys() & groups.keys()
            if repeated:
                ambiguous[label] = {k: groups[k] for k in repeated}
        if changes != row["selection_changes"] or ambiguous != row["ambiguous_selections"]:
            raise ValueError(f"{name}: unreported changes to selected symbols")
