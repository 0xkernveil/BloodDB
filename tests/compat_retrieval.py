"""Differential checks with two trusted native session libraries.

The older reader also serves as a ranking oracle for --where. Seed a
second database with only the documents that satisfy Python predicates.
No filter expression or explanation code runs in that reader.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import random
import sys
import tempfile

from native import ROOT

sys.path.insert(0, str(ROOT / "bindings/python"))
from blooddb import Session

SEED = 800213
CAPACITY = 2 * 1024 * 1024
DIMENSIONS = (1, 3, 4, 5, 16, 19, 32, 63, 129, 257)
# Keep one dimension exclusive to the corpus to exercise skip validation.
QUERY_DIMS = tuple(d for d in DIMENSIONS if d != 32)
WORDS = ["late", "BETA", "café", "CAFÉ", "\u0451\u0436", "\u0415\u0416", "\u0401\u0416", "\u0410\u043d\u043d\u0430", "ø", "Ö", "X_y",
         "서울", "Q", "x0", "λ", "A" * 128, "SHORT", "7", "Δ", "🚲", "note", "CVE-26", "naïve", "x/y"]
PREFIXES = ["", "p%/", "docs/", "\u042e/", "mañana/", "no/such"]


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def key(i):
    return ("docs/", "p%/", "\u042e/", "mañana/")[i % 4] + f"{i:04d}"


def text(rng):
    return " ".join(rng.choices(WORDS, k=rng.randrange(1, 8)))


def document(rng, i):
    value = dict(body=text(rng) + "\n" + text(rng),
                 meta=dict(team="a" if i % 2 else "b", score=rng.randrange(-4, 7)),
                 tags=["public" if i % 3 else "internal", None, i % 10], ok=(i % 7 != 0))
    if i % 5:
        value["parent"] = None if i % 11 else {"id": i}
    return dict(op="put", id=key(i), doc=value)


def embedding(rng, dims=DIMENSIONS):
    return [rng.randrange(-7, 8) for _ in range(rng.choice(dims) - 1)] + [1]


def vector(rng, i):
    return dict(op="vector", id=key(i), vector=embedding(rng))


def seed(rng, previous):
    previous.result("init", "--memory")
    rows = [document(rng, i) for i in range(355)] + [vector(rng, i) for i in range(378)]
    rows.extend({"op": "edge", "from": key(i), "to": key(i + 1), "relation": "ref"} for i in range(16))
    rng.shuffle(rows)
    assert len(previous.batch(rows, capacity=CAPACITY)) == len(rows)
    previous.result("snapshot", "create", "base")
    previous.result("branch", "create", "secondary")
    for n in range(32):
        edits = [document(rng, rng.randrange(355)), vector(rng, rng.randrange(378)), document(rng, rng.randrange(355))]
        args = ("--branch", "secondary") if n % 4 == 0 else ()
        previous.batch(edits, *args)
    return rows


def suite(rng):
    result = []
    for i in range(24):
        row = dict(id=f"id-{i}", text=text(rng), relevant=rng.sample([key(j) for j in range(355)], 3),
                   k=rng.choice([1, 4, 10, 37, 96]))
        if i % 3:
            row["vector"] = embedding(rng, QUERY_DIMS)
        result.append(canonical(row))
    return b"\n".join(result)


def compare_sessions(rng, previous, current):
    counts = Counter()
    proof = hashlib.sha256()

    def compare(op, *args, data=b""):
        a, b = [s.execute(op, *args, data=data, capacity=CAPACITY) for s in (previous, current)]
        assert a == b, (op, args[:3], a[:240], b[:240])
        proof.update(len(a).to_bytes(8, "little"))
        proof.update(a)
        counts[op] += 1

    selectors = ["branch:main", "branch:secondary", "snapshot:base", "rev:123", "rev:572", "rev:749", "rev:793"]
    options = [[], ["--snapshot", "base"], ["--branch", "secondary"], ["--at", "513"], ["--at", "738"], ["--commit", "1"]]
    for i in range(108):
        q = text(rng)
        v = embedding(rng, QUERY_DIMS)
        query = ["--text", q, "--prefix", rng.choice(PREFIXES), "--limit", str(rng.choice([1, 2, 7, 31, 128, 512]))]
        if i % 2:
            query += ["--vector", json.dumps(v)]
        compare("search", *query, *rng.choice(options))
        compare("vector", "search", json.dumps(v), "--limit", str(rng.choice([1, 4, 13, 51])),
                "--prefix", rng.choice(PREFIXES), *rng.choice(options[:3]))
        compare("search-diff", *query, "--from", rng.choice(selectors), "--to", rng.choice(selectors))
        compare("get-many", "--branches", "secondary,main", "--keys", ",".join(key(j) for j in rng.sample(range(375), 8)))
    for i in range(12):
        compare("eval", "--compare", rng.choice(selectors), rng.choice(selectors), "--suite-stdin", data=suite(rng))
        compare("bisect", "--text", text(rng), "--expect", key(i), "--top", "10",
                "--branch", rng.choice(["main", "secondary"]), "--max-steps", "24")
        compare("diff", "snapshot:base", rng.choice(["main", "secondary"]), "--prefix", rng.choice(PREFIXES))
    compare("verify")
    return dict(byte_identical_replies=dict(counts), byte_digest=proof.hexdigest())


def check_explanation(hit, eligible, documents, hybrid):
    detail = hit.pop("explain")
    assert hit["id"] in eligible and detail["cosine"] == hit["vector_score"]
    terms = detail["bm25"]["terms"]
    total = 0.0
    for contribution in sorted(t["contribution"] for t in terms):
        total += contribution
    assert total == (hit["text_score"] or 0.0)
    assert detail["bm25"]["documents"] == documents
    if hybrid:
        rrf = detail["rrf"]
        assert rrf["k"] == 60 and math.isclose(rrf["text"] + rrf["vector"], hit["score"], rel_tol=0, abs_tol=1e-16)
    else:
        assert detail["rrf"] is None
    return len(terms)


def compare_filters(rng, tmp, rows, previous_lib, current):
    cases = [(["meta.score>=3"], lambda d: d["meta"]["score"] >= 3),
             (["meta.team=a", "tags~=public"], lambda d: d["meta"]["team"] == "a" and "public" in d["tags"]),
             (["parent?", "ok!=false", "tags~=null"], lambda d: "parent" in d and d["ok"] and None in d["tags"]),
             (["meta.score<0", "meta.score>=-3", "tags~=internal"],
              lambda d: -3 <= d["meta"]["score"] < 0 and "internal" in d["tags"])]
    proof = hashlib.sha256()
    hits = checks = terms = 0
    for j, (filters, allowed) in enumerate(cases):
        eligible = {r["id"] for r in rows if r["op"] == "put" and allowed(r["doc"])}
        with Session(tmp / f"subset-{j}.bdb", library=previous_lib, buffered=True) as old:
            old.result("init", "--memory")
            selected = [r for r in rows if r.get("id") in eligible]
            assert len(old.batch(selected, capacity=CAPACITY)) == len(selected)
            for i in range(36):
                query = text(rng)
                v = embedding(rng, QUERY_DIMS) if i % 2 else None
                opts = dict(prefix=rng.choice(PREFIXES[:-1]), limit=rng.choice([1, 3, 9, 64, 256]))
                result = current.search(text=query, vector=v, snapshot="base", where=filters, explain=True,
                                        capacity=CAPACITY, **opts)["hits"]
                expected = old.search(text=query, vector=v, capacity=CAPACITY, **opts)["hits"]
                documents = sum(k.startswith(opts["prefix"]) for k in eligible)
                for hit in result:
                    terms += check_explanation(hit, eligible, documents, v is not None)
                    hits += 1
                assert result == expected, (filters, query, opts)
                checks += 1
                proof.update(canonical(result))
                if v is None:
                    continue
                a = current.search(v, snapshot="base", where=filters, explain=True, **opts)
                b = old.search(v, **opts)
                for name in ("scanned", "skipped_dimensions"):
                    assert a[name] == b[name]
                for hit in a["hits"]:
                    assert hit.pop("explain") == dict(cosine=hit["score"], bm25=None, rrf=None)
                    hits += 1
                # A physically smaller database has different revision numbers.
                for reply in (a, b):
                    for hit in reply["hits"]:
                        hit.pop("rev")
                assert a["hits"] == b["hits"]
                proof.update(canonical(a["hits"]))
                checks += 1
    return dict(scenarios=checks, hits=hits, terms=terms, sha256=proof.hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", required=True, type=Path, help="Trusted v0.7.0 native library")
    name = "libblooddb.dylib" if sys.platform == "darwin" else "libblooddb.so"
    parser.add_argument("--current", type=Path, default=ROOT / "build" / name)
    args = parser.parse_args()
    libraries = [args.previous.resolve(strict=True), args.current.resolve(strict=True)]
    hashes = [sha(lib) for lib in libraries]
    if not __debug__ or hashes[0] == hashes[1]:
        parser.error("Use normal Python with assertions and two distinct native libraries")
    rng = random.Random(SEED)
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as root:
        path = Path(root) / "parity.bdb"
        with (Session(path, library=libraries[0], buffered=True) as previous,
              Session(path, library=libraries[1], buffered=True) as current):
            rows = seed(rng, previous)
            initial = sha(path)
            report = compare_sessions(rng, previous, current)
            report["filtered"] = compare_filters(rng, Path(root), rows, libraries[0], current)
            assert sha(path) == initial
    print(json.dumps(dict(seed=SEED, libraries=hashes, **report), indent=2))


if __name__ == "__main__":
    main()
