"""Check scoped top-three results on a synthetic support corpus in a warm session."""
import json
import math
import statistics
import sys
import tempfile
import time
from pathlib import Path

from blooddb import Session
from run_get_many import digest
from run_v4 import BUILD, sha

PAIRS = (
    ("invoice", "bill"), ("shipping", "delivery"), ("return", "refund"),
    ("subscription", "membership"), ("receipt", "proof"), ("address", "location"),
    ("delay", "late"), ("coupon", "voucher"),
)
QUERIES = [(word, f"item{i:03}") for i, pair in enumerate(PAIRS) for word in pair]
ROUNDS = 10


def embed(word: str) -> list[float]:
    return [float(word in pair) for pair in PAIRS]


def populate(db: Session) -> dict[str, list[float]]:
    db.result("init", "--memory")
    vectors: dict[str, list[float]] = {}
    for i in range(128):
        key = f"item{i:03}"
        word, alias = PAIRS[i % len(PAIRS)]
        live = i < 96
        text = word if i < len(PAIRS) else "general support"
        if not live:
            text = f"{word} {alias}"
        db.put(key, {"body": text, "live": int(live)})
        vector = embed(word)
        if i >= len(PAIRS) and live:
            vector[(i + 1) % len(PAIRS)] += i / 128
        db.put_vector(key, vector)
        if live:
            vectors[key] = vector
    return vectors


def expected_ids(mode: str, word: str, vectors: dict[str, list[float]]) -> list[str]:
    # Only the canonical term occurs in scope. It boosts the vector leader
    # in hybrid mode, while an alias adds no lexical rank at all.
    if mode == "lexical":
        return [f"item{i:03}" for i, pair in enumerate(PAIRS) if word == pair[0]]
    query = embed(word)
    scores = {k: sum(a * b for a, b in zip(v, query)) / math.hypot(*v) for k, v in vectors.items()}
    return sorted(scores, key=lambda k: (-scores[k], k))[:3]


def lookup(db: Session, mode: str, word: str, where: str | None) -> list[str]:
    if mode == "lexical":
        reply = db.search(text=word, where=where, limit=3)
    elif mode == "vector":
        reply = db.search(embed(word), where=where, limit=3)
    else:
        reply = db.search(text=word, vector=embed(word), where=where, limit=3)
    return [hit["id"] for hit in reply["hits"]]


def measure(db: Session, mode: str, vectors: dict[str, list[float]], library: Path) -> None:
    expected = [expected_ids(mode, word, vectors) for word, _ in QUERIES]
    target = digest(expected)
    for word, _ in QUERIES:
        unfiltered = lookup(db, mode, word, None)
        assert any(key not in vectors for key in unfiltered), (mode, word, unfiltered)
    samples: list[float] = []
    for i in range(ROUNDS + 1):
        start = time.perf_counter_ns()
        actual = [lookup(db, mode, word, "live=1") for word, _ in QUERIES]
        elapsed = time.perf_counter_ns() - start
        assert actual == expected and digest(actual) == target, (mode, actual)
        if i:
            samples.append(round(len(QUERIES) * 1e9 / elapsed, 1))
    hit1 = sum(row[:1] == [key] for row, (_, key) in zip(expected, QUERIES))
    print(json.dumps({
        "mode": mode, "hit1": hit1, "queries": QUERIES, "results": expected,
        "sha256": target, "library_sha256": sha(library), "qps": samples,
        "median_qps": statistics.median(samples),
    }))


def main() -> None:
    if not __debug__:
        raise SystemExit("Run Python with assertions enabled")
    library = BUILD / ("libblooddb.dylib" if sys.platform == "darwin" else "libblooddb.so")
    with (
        tempfile.TemporaryDirectory(dir=BUILD) as tmp,
        Session(Path(tmp) / "support.bdb", library=library, buffered=True) as db,
    ):
        vectors = populate(db)
        for mode in ("lexical", "vector", "hybrid"):
            measure(db, mode, vectors, library)


if __name__ == "__main__":
    main()
