"""Generate a scrambled, simple RMAT graph and verify by ordinary serial BFS."""
from array import array
from collections import Counter, deque
from functools import lru_cache
import hashlib
import itertools
from pathlib import Path
import random
import struct
import sys


SCALE = 20
FACTOR = 16
SEED = 0xBEEFB305
# The first file is timed; the second exercises islands and long thin paths.
INPUTS = {
    "rmat20.csr": "ead3c195bad9e4d9dcd99a1d3ebafdc140eae1b0ca30aaf27589f983eecd4c3a",
    "islands.csr": "c64de0cdc9d5ced92c883aa2b1f383793455a6bf483fbda2860bfcdc27a325bf",
}


def _quadrants(scale):
    # Four base-4 digits encode four independent quadrant choices. Quantize
    # the joint CDF once to 16 bits using integer midpoints, without floats.
    table = []
    total = 0
    for digits in itertools.product(range(4), repeat=4):
        prob = 1
        mask = 0
        for digit in digits:
            prob *= (57, 19, 19, 5)[digit]
            mask = (mask << 1) | (digit & 1) | ((digit >> 1) << scale)
        total += prob
        stop = (total * 65536 + 50_000_000) // 100_000_000
        table.extend([mask] * (stop - len(table)))
    return table


def _rmat(scale, factor, seed):
    rng = random.Random(seed)
    n = 1 << scale
    vertex = list(range(n))
    rng.shuffle(vertex)
    table = _quadrants(scale)
    edges = []
    for _ in range(n * factor):
        draw = rng.getrandbits(4 * scale)
        xy = 0
        for _ in range(scale // 4):
            xy = (xy << 4) | table[draw & 0xffff]
            draw >>= 16
        u, v = vertex[xy >> scale], vertex[xy & (n - 1)]
        if u != v:
            if u > v:
                u, v = v, u
            edges.append((u << 32) | v)
    edges.sort()
    return edges


def _pack(n: int, edges: list[int], roots=None) -> bytes:
    # Input pairs have u < v. Sorted pairs yield sorted neighbor lists in
    # both directions when inserted in this order. Skip duplicate samples.
    degree = array("I", [0]) * n
    prev = -1
    for edge in edges:
        if edge != prev:
            degree[edge >> 32] += 1
            degree[edge & 0xffffffff] += 1
            prev = edge
    offsets = array("I", itertools.accumulate(degree, initial=0))
    if roots is None:
        roots = list(itertools.islice((i for i, d in enumerate(degree) if d >= 2), 4))
    neighbors = array("I", [0]) * offsets[-1]
    next_slot = offsets[:]
    prev = -1
    for edge in edges:
        if edge == prev:
            continue
        prev = edge
        u, v = edge >> 32, edge & 0xffffffff
        neighbors[next_slot[u]] = v
        neighbors[next_slot[v]] = u
        next_slot[u] += 1
        next_slot[v] += 1
    header = struct.pack("<4sIII", b"BFS1", n, len(neighbors), len(roots))
    if sys.byteorder != "little":
        offsets.byteswap()
        neighbors.byteswap()
    return b"".join((header, struct.pack(f"<{len(roots)}I", *roots), offsets, neighbors))


def _islands() -> bytes:
    pairs = [(i, i + 1) for i in range(130)]
    pairs += [(131, i) for i in range(132, 195)]
    pairs += [(i, 196) for i in range(132, 195)]
    return _pack(201, sorted((u << 32) | v for u, v in pairs), [0, 65, 131, 200])


def prepare(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for name, expected in INPUTS.items():
        path = root / name
        if not path.is_file():
            raw = _islands() if name == "islands.csr" else _pack(1 << SCALE, _rmat(SCALE, FACTOR, SEED))
            path.write_bytes(raw)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unexpected graph digest: {path}")


def cases(root: Path) -> list[dict]:
    return [
        dict(name=f"bfs/{Path(name).stem}-{threads}t", mode=f"{threads}t", file=name,
             sha256=digest, cores=threads, hot=["bfs_step", "bfs_walk"],
             timed=name == "rmat20.csr")
        for name, digest in INPUTS.items() for threads in (1, 4)
    ]


def diagnostic_cases(root: Path) -> list[dict]:
    """Separate process costs from additional traversals, outside the standings."""
    graph = "rmat20.csr"
    return [
        dict(name=f"bfs/rmat20-{mode}", mode=mode, file=graph,
             sha256=INPUTS[graph], cores=cores, hot=["bfs_step", "bfs_walk"], timed=False)
        for mode, cores in (("decode", 1), ("1tx8", 1), ("4tx8", 4))
    ]


def _reference(raw: bytes) -> bytes:
    magic, n, m, count = struct.unpack_from("<4sIII", raw)
    if magic != b"BFS1" or len(raw) != 16 + 4 * (count + n + 1 + m):
        raise ValueError("invalid CSR header")
    words = array("I")
    words.frombytes(memoryview(raw)[16:])
    if sys.byteorder != "little":
        words.byteswap()
    roots = words[:count]
    offsets = words[count:count + n + 1]
    nbr = words[count + n + 1:]
    result = bytearray()
    for root in roots:
        distance = array("i", [-1]) * n
        distance[root] = 0
        q = deque([root])
        while q:
            u = q.popleft()
            d = distance[u] + 1
            for v in nbr[offsets[u]:offsets[u+1]]:
                if distance[v] == -1:
                    distance[v] = d
                    q.append(v)
        freq = Counter(distance)
        levels = max(freq) + 1
        result.extend(struct.pack("<III", root, freq[-1], levels))
        result.extend(struct.pack(f"<{levels}I", *(freq[i] for i in range(levels))))
    return bytes(result)


@lru_cache(maxsize=4)
def _checked(path: Path, digest: str) -> tuple[bytes, bytes]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"corrupt CSR: {path}")
    return raw[:16], _reference(raw)


def oracle(root: Path, case: dict) -> bytes:
    header, histograms = _checked(root / case["file"], case["sha256"])
    if case["mode"] == "decode":
        return header
    return histograms * (8 if case["mode"] in ("1tx8", "4tx8") else 1)
