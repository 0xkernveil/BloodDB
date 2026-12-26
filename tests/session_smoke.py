"""Run from the root with PYTHONPATH=bindings/python after make bindings."""
from pathlib import Path
import fcntl
import json
import os
import shutil
import subprocess
import tempfile

from blooddb import BloodDBError, Database, Session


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
