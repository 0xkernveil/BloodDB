"""Run from the root with PYTHONPATH=bindings/python after make bindings."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import struct
import tempfile

from blooddb import BloodDBError, Database, ResponseTooLarge


def smoke(path):
    db = Database(path, buffered=True)
    assert db.result("init") == {"latest_rev": 0}
    assert db.put("k", {"x": "雪"})["rev"] == 1
    assert json.loads(db.get("k")) == {"x": "雪"}
    db.result("snapshot", "create", "base")
    db.result("branch", "create", "test")
    db.put("k", "новый\nтекст", "--branch", "test")
    db.result("merge", "test")
    assert db.get("k").decode() == "новый\nтекст"
    assert json.loads(db.get("k", "--snapshot", "base")) == {"x": "雪"}
    raw = bytes(range(256)) * 1024
    db.put("bin", raw)
    assert db.get("bin") == raw
    for _ in range(10):
        try:
            db.get("absent")
        except BloodDBError as exc:
            assert (exc.status, exc.code) == (3, "ERR_NOT_FOUND")
        else:
            raise AssertionError("expected missing key")
    try:
        db.execute("put", "once", "{}", capacity=1)
    except ResponseTooLarge as exc:
        assert exc.status == 0 and exc.size > 1
    else:
        raise AssertionError("expected short output")
    assert len(db.result("history", "once")["revisions"]) == 1
    assert db.result("verify")["latest_rev"] == 5
    db = Database(path.with_suffix(".memory.bdb"), buffered=True)
    db.result("init", "--memory")
    assert len(db.batch([
        {"op": "put", "id": "p", "text": "first"},
        {"op": "vector", "id": "p", "vector": [1, 0, 0, 0]},
        {"op": "edge", "from": "p", "relation": "mentions", "to": "q"},
    ])) == 3
    db.result("snapshot", "create", "base")
    db.put_vector("q", struct.pack("<4f", 0., 1., 0., 0.))
    db.put_vector("r", [0.1, 0.9, 0, 0])
    assert [r["id"] for r in db.search("q", limit=2)["hits"]] == ["q", "r"]
    assert db.search([0, 1, 0, 0], "--snapshot", "base")["hits"][0]["id"] == "p"
    assert db.search(struct.pack("<4f", 1., 0., 0., 0.), prefix="p")["scanned"] == 1
    assert db.edges("q", "--incoming")[0]["from"] == "p"
    assert db.result("verify")["latest_rev"] == 5


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root:
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(smoke, [Path(root) / f"demo {i}.bdb" for i in range(8)]))
    print("PASS ctypes, 8 independent files on 4 threads")
