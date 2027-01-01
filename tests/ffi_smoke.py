"""Run from the root with PYTHONPATH=bindings/python after make bindings."""
from array import array
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import struct
import tempfile
from threading import Barrier

from blooddb import BloodDBError, Database, ResponseTooLarge


def smoke(path):
    db = Database(path, buffered=True)
    assert db.result("init") == {"latest_rev": 0}
    assert db.put("k", {"x": "雪"})["rev"] == 1
    assert json.loads(db.get("k")) == {"x": "雪"}
    db.result("snapshot", "create", "base")
    db.result("branch", "create", "test")
    db.put("k", "new\ntext 🌍", "--branch", "test")
    assert db.get_many(["k", "absent"], branches=("test", "main"), limit=3) == [
        dict(branch="test", commit=4, key="k", found=True, rev=2, kind="text", text="new\ntext 🌍"),
        dict(branch="test", commit=4, key="absent", found=False),
        dict(branch="main", commit=1, key="k", found=True, rev=1, kind="json", doc={"x": "雪"}),
    ]
    assert db.get_many(["k"], branches_prefix="none") == []
    assert db.get_many(["k"], branches_prefix="te")[0]["text"] == "new\ntext 🌍"
    for args in ({"branches": ["main\0other"]}, {"branches_prefix": "m\0"},
                 {"branches": ["main"], "keys": ["k\0"]}):
        try:
            db.get_many(**{"keys": ["k"], **args})
        except BloodDBError as exc:
            assert (exc.status, exc.code) == (2, "ERR_INVALID_ARG")
        else:
            raise AssertionError("NUL reached an argument")
    for args in ({}, {"branches": ["test"], "branches_prefix": ""},
                 {"branches": ["main,test"]}, {"branches": "main"},
                 {"branches": ["main"], "keys": ["k,other"]}, {"branches": ["main"], "limit": True}):
        try:
            db.get_many(**{"keys": ["k"], **args})
        except (ValueError, TypeError):
            pass
        else:
            raise AssertionError("invalid get_many arguments")
    db.result("merge", "test")
    assert db.get("k").decode() == "new\ntext 🌍"
    assert json.loads(db.get("k", "--snapshot", "base")) == {"x": "雪"}
    raw = bytes(range(256)) * 1024
    db.put("bin", raw)
    assert db.get("bin") == raw
    try:
        db.get_many(["bin"], branches=["main"])
    except ResponseTooLarge as exc:
        assert exc.status == 0 and exc.size > len(raw)
        row, = db.get_many(["bin"], branches=["main"], capacity=exc.size)
        assert row["kind"] == "bytes" and row["found"]
    else:
        raise AssertionError("expected a single call with bounded capacity")
    for _ in range(10):
        try:
            db.get("absent")
        except BloodDBError as exc:
            assert (exc.status, exc.code) == (3, "ERR_NOT_FOUND")
        else:
            raise AssertionError("expected missing key")
    for count, capacity in enumerate((0, 1), start=1):
        try:
            db.execute("put", "once", "{}", capacity=capacity)
        except ResponseTooLarge as exc:
            assert exc.status == 0 and exc.size > capacity
        else:
            raise AssertionError("expected short output")
        assert len(db.result("history", "once")["revisions"]) == count
    for invalid in (False, True, -1, 1.5):
        try:
            db.result("put", "never", "{}", capacity=invalid)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Accepted invalid capacity {invalid!r}")
    assert Database(path).result("verify")["latest_rev"] == 6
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
    floats = array("f", [0., 1., 0., 0.])
    packed = struct.pack("<4f", *floats)
    padded = bytearray(byte for item in packed for byte in (item, 0))
    for value in (packed, bytearray(packed), memoryview(packed), memoryview(padded)[::2],
                  floats, memoryview(floats)):
        db.put_vector("buffer", value)
        assert db.execute("vector", "get", "buffer", "--raw") == packed
        result = db.search(value, prefix="buffer")
        assert (result["dimensions"], result["scanned"], result["skipped_dimensions"]) == (4, 1, 0)


def compete(path):
    """The contenders share a reviewed head and have no automatic retry."""
    db = Database(path, buffered=True)
    db.result("init", "--memory")
    db.put("task", {"version": 0})
    db.result("snapshot", "create", "base")
    db.result("branch", "create", "agent")
    n = 8
    gate = Barrier(n, timeout=15)

    def publish(worker, head):
        client = Database(path, buffered=True)
        gate.wait()
        try:
            client.batch([
                {"op": "put", "id": "task", "doc": {"worker": worker, "parent": head}},
                {"op": "vector", "id": "task", "vector": [1, worker]},
                {"op": "edge", "from": "task", "relation": "assigned", "to": "agent",
                 "doc": {"worker": worker, "parent": head}},
            ], "--branch", "agent", "--if-head", head)
            return worker
        except BloodDBError as exc:
            # One writer can be busy, or have finished before we got its lock.
            assert (exc.status, exc.code) in {(1, "ERR_IO"), (5, "ERR_HEAD_CHANGED")}
            return None

    with ThreadPoolExecutor(max_workers=n) as pool:
        for tick in range(1, 21):
            head = next(b["commit"] for b in db.result("branch", "list")["branches"] if b["name"] == "agent")
            futures = [pool.submit(publish, worker, head) for worker in range(n)]
            worker, = [r for f in futures if (r := f.result()) is not None]
            view = ("--branch", "agent")
            assert json.loads(db.get("task", *view)) == {"worker": worker, "parent": head}
            assert db.execute("vector", "get", "task", "--raw", *view) == struct.pack("<ff", 1, worker)
            edge, = db.edges("task", *view)
            assert edge["properties"] == {"worker": worker, "parent": head}
            assert db.result("verify")["latest_rev"] == 1 + 3 * tick
    assert db.result("status")["commit"] == 1
    assert db.get("task") == db.get("task", "--snapshot", "base")
    # Once there is no contention an obsolete precondition must still fail.
    try:
        db.put("task", "stale", "--branch", "agent", "--if-head", head)
    except BloodDBError as exc:
        assert (exc.status, exc.code) == (5, "ERR_HEAD_CHANGED")
    else:
        raise AssertionError("an obsolete head was accepted")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root:
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(smoke, [Path(root) / f"demo {i}.bdb" for i in range(8)]))
        compete(Path(root) / "contended.bdb")
    print("PASS ctypes, 8 independent files, 20 guarded rounds of 8 writers on one branch")
