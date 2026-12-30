"""Run from the root with PYTHONPATH=bindings/python after make bindings."""
from pathlib import Path
import fcntl
import json
import os
import shutil
import subprocess
import tempfile

from blooddb import BloodDBError, Database, ResponseTooLarge, Session


CLI = Path(__file__).resolve().parents[1] / "build" / "blooddb"


def smoke(path):
    with Session(path, buffered=True) as db:
        assert db.result("init") == {"latest_rev": 0}
        assert db.put("k", {"n": 1})["rev"] == 1
        assert json.loads(db.get("k")) == {"n": 1}
        db.result("snapshot", "create", "base")
        db.result("branch", "create", "work")
        db.put("k", {"n": 2}, "--branch", "work")
        assert json.loads(db.get("k")) == {"n": 1}
        assert json.loads(db.get("k", "--branch", "work")) == {"n": 2}
        assert json.loads(db.get("k", "--snapshot", "base")) == {"n": 1}
        subprocess.check_call([CLI, "--durability", "buffered", "put", path, "k", '{"n":9}'])
        assert json.loads(db.get("k")) == {"n": 9}
        other = Database(path, buffered=True)
        other.put("k", {"n": 10})
        assert json.loads(db.get("k")) == {"n": 10}
        db.put_vector  # attribute exists on Database
    try:
        db.get("k")
    except BloodDBError as exc:
        assert exc.code == "ERR_INVALID_ARG"
    else:
        raise AssertionError("closed session accepted a command")

    with Session(path.with_suffix(".memory.bdb"), buffered=True) as mem:
        mem.result("init", "--memory")
        mem.batch([
            {"op": "put", "id": "p", "text": "first"},
            {"op": "vector", "id": "p", "vector": [1, 0, 0, 0]},
            {"op": "edge", "from": "p", "relation": "mentions", "to": "q"},
        ])
        assert mem.search("p")["hits"][0]["id"] == "p"
        assert mem.edges("q", "--incoming")[0]["from"] == "p"
        assert mem.result("verify")["ok"]
        oracle = Database(path.with_suffix(".memory.bdb"), buffered=True)
        mem.result("snapshot", "create", "base")
        for i in range(5):
            for view in ([], ["--commit", "1"], ["--snapshot", "base"], ["--at", "2"]):
                for args in (["search", "--text", "first second", "--vector", "[1,0,0,0]"],
                             ["context", "--text", "first", "--direction", "in"],
                             ["context", "--text", "first", "--direction", "both", "--relation", "mentions"]):
                    assert mem.execute(*args, *view) == oracle.execute(*args, *view)
            mem.batch([dict(op="put", id="p", text="first" if i % 2 else "second"),
                       {"op": "edge", "from": str(i), "relation": "mentions", "to": "p"}])
        mem.result("branch", "create", "work")
        mem.put("p", {"note": "changed"}, "--branch", "work")
        suite = [dict(id="q", text="second", relevant=["p"])]
        for client in (mem, oracle):
            report = client.review("work", eval_suite=suite)
            assert report["verdict"] == "BLOCKED"
            assert client.merge("work", preview=True, eval_suite=suite)["retrieval"] == report["retrieval"]
            try:
                client.merge("work", eval_suite=suite)
            except BloodDBError as exc:
                assert exc.code == "ERR_INVARIANT"
            else:
                raise AssertionError("regressing apply succeeded")
        mem.put("after", {"ok": True})
        oracle.put("p", {"note": "external"})
        assert mem.search(text="external") == oracle.search(text="external")
        # A partial index must never supply results after the dictionary fills.
        mem.put("large", {"body": " ".join(f"t{i}" for i in range(66000))})
        for query in ("external", "t65536", "external t65999"):
            assert mem.search(text=query) == oracle.search(text=query)

    gone = path.with_name("gone.bdb")
    session = Session(gone, buffered=True)
    session.result("init")
    session.put("k", {"n": 1})
    os.unlink(gone)
    try:
        session.get("k")
    except BloodDBError as exc:
        assert exc.code == "ERR_IO"
    else:
        raise AssertionError("unlinked database stayed readable")
    session.close()
    session.close()

    v0 = path.with_name("legacy.bdb")
    other = path.with_name("legacy-other.bdb")
    with Session(v0, buffered=True) as legacy:
        assert legacy.result("init", "--format", "v0") == {"latest_rev": 0}
        legacy.result("put", "k", '{"n":1}')
        assert legacy.result("get", "k")["doc"] == {"n": 1}
        peer = Database(other, buffered=True)
        peer.result("init", "--format", "v0")
        peer.result("put", "k", '{"n":2}')
        assert v0.stat().st_size == other.stat().st_size
        shutil.copyfile(other, v0)
        assert legacy.result("get", "k")["doc"] == {"n": 2}

    left = path.with_name("same-a.bdb")
    right = path.with_name("same-b.bdb")
    with Session(left, buffered=True) as current:
        current.result("init")
        current.put("k", {"n": 1})
        peer = Database(right, buffered=True)
        peer.result("init")
        peer.put("k", {"n": 8})
        if left.stat().st_size == right.stat().st_size:
            shutil.copyfile(right, left)
            assert json.loads(current.get("k")) == {"n": 8}
        else:
            shutil.copyfile(right, left)
            assert json.loads(current.get("k")) == {"n": 8}

    compacted = path.with_name("compact-src.bdb")
    with Session(compacted, buffered=True) as db:
        db.result("init")
        db.put("k", {"n": 1})
        db.put("k", {"n": 2})
        out = path.with_name("compact-dst.bdb")
        result = db.result("compact", "--output", out)
        assert result["latest_rev"] == 2
        assert json.loads(db.get("k")) == {"n": 2}

    # Repeated snapshot reads can retain one verified pending map. The
    # active tree has since folded those rows, so the selected view must
    # notice damage to an unrelated row of its own pending transaction.
    pending = path.with_name("cached-view.bdb")
    with Session(pending, buffered=True) as db:
        db.result("init")
        db.batch([dict(op="put", id="unrelated", text="tamper-unselected"),
                  dict(op="put", id="key", text="snapshot")])
        db.result("snapshot", "create", "pin")
        db.batch([dict(op="put", id=f"z/{i}", doc={"n": i}) for i in range(512)])
        db.put("key", "active")
        for _ in range(3):
            assert db.get("key", "--snapshot", "pin") == b"snapshot"
            assert db.get("key") == b"active"
        image = pending.read_bytes()
        stamp = pending.stat().st_mtime_ns
        at = image.index(b"tamper-unselected")
        with pending.open("r+b") as f:
            f.seek(at)
            f.write(b"x")
        os.utime(pending, ns=(stamp, stamp + 2_000_000_000))
        try:
            db.get("key", "--snapshot", "pin")
        except BloodDBError as exc:
            assert exc.code == "ERR_CORRUPT"
        else:
            raise AssertionError("cache hid modified snapshot transaction")
        pending.write_bytes(image)
        db.put("key", "after error")
        assert db.get("key", "--snapshot", "pin") == b"snapshot"
        other = Database(pending, buffered=True)
        assert other.get("key") == b"after error"
        other.result("snapshot", "drop", "pin")
        other.result("snapshot", "create", "pin")
        assert db.get("key", "--snapshot", "pin") == b"after error"
        db.put("key", "after replacement")
        assert other.get("key", "--snapshot", "pin") == b"after error"
        assert other.get("key") == b"after replacement"

    indexed = path.with_name("page-cache.bdb")
    with Session(indexed, buffered=True) as db:
        db.result("init")
        db.batch([dict(op="put", id=f"k/{i:04d}", doc={"n": i}) for i in range(1024)], capacity=131072)
        db.result("snapshot", "create", "base")
        db.result("branch", "create", "peer")
        assert json.loads(db.get("k/0001")) == {"n": 1}
        peer = Database(indexed, buffered=True)
        peer.put("k/0001", {"n": 77}, "--branch", "peer")
        rows = db.get_many(["k/0001"], branches=["peer", "main"])
        assert [x["doc"]["n"] for x in rows] == [77, 1]
        db.put("k/0001", {"n": 99})
        assert json.loads(db.get("k/0001", "--snapshot", "base")) == {"n": 1}
        assert json.loads(db.get("k/0001")) == {"n": 99}
        # In-place corruption preserves the publication slots, UUID, file
        # identity and size. An independently changed mtime must invalidate.
        assert json.loads(db.get("k/0002")) == {"n": 2}
        data = indexed.read_bytes()
        first_page = data.index(b"PAG2")
        at = first_page + 30
        stamp = indexed.stat().st_mtime_ns
        with indexed.open("r+b") as f:
            f.seek(at)
            f.write(bytes([data[at] ^ 1]))
        os.utime(indexed, ns=(stamp, stamp + 2_000_000_000))
        try:
            db.get("k/0002")
        except BloodDBError as exc:
            assert exc.code == "ERR_CORRUPT"
        else:
            raise AssertionError("cache hid modified leaf")
        indexed.write_bytes(data)
        assert json.loads(db.get("k/0002")) == {"n": 2}
        # A replacement with a new UUID can reuse physical offsets.
        dest = path.with_name("page-cache-new.bdb")
        peer.result("compact", "--output", dest)
        os.replace(dest, indexed)
        assert json.loads(db.get("k/0001", "--branch", "peer")) == {"n": 77}
        # A warm session reads both publications in its header buffer.
        # Only the 64-byte file header belongs in the archive.
        archive = path.with_name("cached.dump")
        db.result("dump", "--output", archive)
        restored = Database(path.with_name("cached-restored.bdb"), buffered=True)
        restored.result("load", archive)
        assert json.loads(restored.get("k/0001", "--branch", "peer")) == {"n": 77}
        assert json.loads(restored.get("k/0001", "--snapshot", "base")) == {"n": 1}
        assert restored.result("verify")["ok"]
        assert db.result("verify")["ok"]

    sized = path.with_name("capacity.bdb")
    with Session(sized, buffered=True) as db:
        db.result("init", capacity=2 * 1024 * 1024)
        for capacity in (0, 1):
            try:
                db.execute("put", "once", "{}", capacity=capacity)
            except ResponseTooLarge as exc:
                assert exc.status == 0 and exc.size > capacity
            else:
                raise AssertionError("Session ignored a smaller output capacity")
        assert db.result("verify")["latest_rev"] == 2
        for invalid in (-1, True):
            try:
                db.execute("put", "never", "{}", capacity=invalid)
            except ValueError:
                pass
            else:
                raise AssertionError("Invalid capacity reached the ABI")
        assert Database(sized).result("verify")["latest_rev"] == 2

    leftover = path.with_name("stdin.bdb")
    with Session(leftover, buffered=True) as db:
        db.result("init")
        held = leftover.open("rb")
        fcntl.flock(held, fcntl.LOCK_EX)
        try:
            db.put("k", "PREV")
        except BloodDBError as exc:
            assert exc.code == "ERR_IO"
        else:
            raise AssertionError("contended stdin write succeeded")
        fcntl.flock(held, fcntl.LOCK_UN)
        held.close()
        db.put("k", "NEXT")
    reader = Database(leftover, buffered=True)
    assert reader.get("k") == b"NEXT"

    timed = path.with_name("timeout.bdb")
    with Session(timed, buffered=True, lock_timeout_ms=200) as db:
        db.result("init")
        held = timed.open("rb")
        fcntl.flock(held, fcntl.LOCK_EX)
        try:
            db.put("k", {"n": 1})
        except BloodDBError as exc:
            assert exc.code == "ERR_IO"
        else:
            raise AssertionError("session ignored a contended lock")
        fcntl.flock(held, fcntl.LOCK_UN)
        held.close()
        db.put("k", {"n": 1})
        assert json.loads(db.get("k")) == {"n": 1}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root:
        smoke(Path(root) / "session.bdb")
    print("PASS Python session handle, refresh, memory commands and close")
