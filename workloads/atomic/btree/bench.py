"""Deterministic PCG64 YCSB-style traces; oracle is a direct-address table."""
from array import array
from bisect import bisect_right
from functools import lru_cache
import hashlib
from itertools import accumulate
from pathlib import Path
import struct
import sys


SIZE = 10_000_000
SEED = 0xB7EE2076
INPUTS = {
    "ycsb10m.bin": "884aedd5f0fea866c208c5078c3c480761949b5220c7e3381deb356107801c21",
    "collapse.bin": "8ed95bc7035a8c42201eb8f3e257f6e2dce9358606ad5480b76993f672fe5794",
}
MASK = (1 << 64) - 1
GET, PUT, SCAN, ERASE = range(4)
INIT = 0xCBF29CE484222325


class PCG64:
    """PCG XSL RR 128/64, set-sequence, stream 54."""

    def __init__(self, seed):
        self.state = 0
        self.next()
        self.state += seed
        self.next()

    def next(self):
        x = (self.state * 47026247687942121848144207491837523525 + 109) & ((1 << 128) - 1)
        self.state = x
        word = ((x >> 64) ^ x) & MASK
        rot = x >> 122
        return ((word >> rot) | (word << (64 - rot))) & MASK

    def below(self, n):
        # A multiple-of-n acceptance interval avoids modulo bias.
        limit = (1 << 64) % n
        x = self.next()
        while x < limit:
            x = self.next()
        return x % n


def _trace(n: int, seed: int, *, collapse=False) -> bytes:
    rng = PCG64(seed)
    keys = array("I", range(n))
    for i in range(n - 1, 0, -1):
        j = rng.below(i + 1)
        keys[i], keys[j] = keys[j], keys[i]

    # Integer harmonic weights (Zipf exponent 1), then scramble by the
    # randomized build order. No platform-dependent pow or NumPy version.
    cdf = array("Q", accumulate((1 << 48) // i for i in range(1, n + 1)))

    def zipf():
        return keys[bisect_right(cdf, rng.below(cdf[-1]))]

    stream = array("I", keys)
    c = max(100, n // 10)
    for _ in range(c):
        stream.append(zipf())
    a = c & ~1
    # Independently randomized read and update ranks, exactly half of each.
    for _ in range(a // 2):
        first = rng.below(2)
        stream.append((first << 28) | zipf())
        stream.append(((1 - first) << 28) | zipf())
    e = max(20, (n // 4000) * 20)
    for group in range(e // 20):
        insert = rng.below(20)
        for j in range(20):
            if j == insert:
                stream.append((PUT << 28) | (n + group))
            else:
                stream.append((SCAN << 28) | zipf())
    start = len(stream)
    if collapse:
        for i in range(n + e // 20):
            rank = keys[i] if i < n else i
            stream.append((ERASE << 28) | rank)
            stream.append(rank)
        for rank in keys[::3]:
            stream.append((PUT << 28) | rank)
            stream.append(rank)
        stream.append(SCAN << 28)
    else:
        for i in range(n // 10):
            rank = keys[i]
            stream.append((ERASE << 28) | rank)
            stream.append(rank)  # miss even if the leaf was just merged
            if i & 1:
                stream.append((PUT << 28) | rank)
            stream.append(keys[rng.below(n)])
    header = struct.pack("<4sIIIII", b"BT32", n, c, a, e, len(stream) - start)
    if sys.byteorder != "little":
        stream.byteswap()
    return header + stream.tobytes()


def prepare(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for name, expected in INPUTS.items():
        path = root / name
        if not path.exists():
            small = name == "collapse.bin"
            path.write_bytes(_trace(8192 if small else SIZE, SEED, collapse=small))
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unexpected trace digest: {path}")


def cases(root: Path) -> list[dict]:
    return [
        dict(name=f"btree/{Path(name).stem}-{mode}", mode=mode, file=name,
             sha256=digest, cores=1, hot=["btree_put", "btree_find", "btree::Tree::erase", "btree::Tree::scan"],
             timed=name == "ycsb10m.bin")
        for name, digest in INPUTS.items() for mode in ("u64", "key16")
    ]


def _fold(h: int, value: int) -> int:
    return ((h ^ value) * 0x100000001B3) & MASK


def _reference(raw: bytes) -> bytes:
    tag, n, c, a, e, mixed = struct.unpack_from("<4sIIIII", raw)
    if tag != b"BT32" or len(raw) != 24 + 4 * (n + c + a + e + mixed):
        raise ValueError("invalid trace")
    words = array("I")
    words.frombytes(memoryview(raw)[24:])
    if sys.byteorder != "little":
        words.byteswap()
    # Rank ordering is identical in both key representations. This table has
    # no tree, page links or split algorithm in common with the implementations.
    slots = array("Q", range(1, n + 1))
    slots.extend(array("Q", [0]) * e)

    def scan(start, count):
        h = INIT
        for i in range(start, len(slots)):
            v = slots[i]
            if v:
                h = _fold(h, v)
                count -= 1
                if count == 0:
                    break
        return h

    base = scan(0, len(slots))
    answers = [base, base]
    index = n
    for length in (c, a, e, mixed):
        h = INIT
        for _ in range(length):
            op, rank = divmod(words[index], 1 << 28)
            prev = slots[rank]
            if op == PUT:
                slots[rank] = ((index + 1) << 32) | (rank + 1)
            elif op == ERASE:
                slots[rank] = 0
            elif op == SCAN:
                prev = scan(rank, 100)
            elif op != GET:
                raise ValueError("unknown operation")
            h = _fold(h, prev)
            index += 1
        answers.append(h)
    answers.append(scan(0, len(slots)))
    return struct.pack("<7Q", *answers)


@lru_cache(maxsize=4)
def _checked(path: Path, digest: str) -> bytes:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"corrupt trace: {path}")
    return _reference(raw)


def oracle(root: Path, case: dict) -> bytes:
    return _checked(root / case["file"], case["sha256"])
