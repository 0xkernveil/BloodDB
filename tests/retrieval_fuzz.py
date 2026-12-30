"""Compare native session indexes against the one-shot scanner after every edit."""
import hashlib
from pathlib import Path
import random
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bindings/python"))
from blooddb import Database, Session


def check(path):
    rng = random.Random(90128)
    proof = hashlib.sha256()
    oracle = Database(path, buffered=True)
    oracle.result("init", "--memory")
    words = ["alpha", "beta", "CAFÉ", "a_b", "delta", "\u0401\u0436"]
    keys = [f"p/{i:03d}" for i in range(160)]
    pairs = [(key, f"r{i}", keys[i]) for key in keys for i in range(2)]
    rows = [dict(op="put", id=k, text=" ".join(rng.choices(words, k=8))) for k in keys]
    rows[0]["text"] = "anchor"
    rows.extend(dict(op="vector", id=k, vector=[1, rng.randint(-4, 4)]) for k in keys)
    rows.extend({"op": "edge", "from": a, "relation": r, "to": b} for a, r, b in pairs)
    oracle.batch(rows, capacity=1048576)
    oracle.result("snapshot", "create", "base")
    oracle.result("branch", "create", "work")
    with Session(path, buffered=True) as db:
        for i in range(125):
            k = rng.choice(keys[2:])
            a, r, b = rng.choice(pairs)
            branch = ["--branch", "work"] if i % 3 == 0 else []
            db.batch([dict(op="put", id=k, doc={"body": " ".join(rng.choices(words, k=4))}),
                      {"op": "edge", "from": a, "relation": r, "to": b, "doc": {"i": i}}], *branch)
            q = " ".join(rng.choices(words, k=3))
            view = rng.choice([[], ["--commit", "1"], ["--snapshot", "base"], ["--at", "530"], ["--branch", "work"]])
            for args in (["search", "--text", q, *view],
                         ["search", "--text", q, "--vector", "[1,-1]", "--prefix", rng.choice(["p/", "p/0"]), *view],
                         ["context", "--text", q, "--direction", "both", "--max-edges", "5", *view],
                         ["context", "--text", "anchor", "--direction", "in", "--relation", "r0",
                          "--max-edges", "10", *branch]):
                actual = db.execute(*args)
                expected = oracle.execute(*args)
                if actual != expected:
                    raise AssertionError((i, args, actual[:120], expected[:120]))
                proof.update(actual)
    print("PASS 500 byte-identical session and scan replies", proof.hexdigest())


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as root:
        check(Path(root) / "fuzz.bdb")
