import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from bindings.python.blooddb import Database, Session, BloodDBError

LIB = Path("build") / ("libblooddb.dylib" if sys.platform == "darwin" else "libblooddb.so")
BIN = Path(os.environ.get("BLOODDB_BIN", "build/blooddb")).resolve()


class Bundles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a, self.b = self.root / "source.bdb", self.root / "target.bdb"
        for db in self.a, self.b:
            self.cli("init", db, "--memory")
            self.cli("put", db, "old", "{}")
        self.cli("branch", self.a, "create", "work")
        edits = [{"op": "delete", "id": "old"}, {"op": "put", "id": "a", "doc": {"n": 2}},
                 {"op": "put", "id": "b", "text": "café"}, {"op": "put", "id": "c", "base64": "AP8="},
                 {"op": "vector", "id": "a", "vector": [1, 2]},
                 {"op": "edge", "from": "a", "relation": "link", "to": "b"}]
        self.cli("batch", self.a, "--atomic", "--branch", "work",
                 data="\n".join(map(json.dumps, edits)).encode())
        self.raw = self.cli("bundle", "create", self.a, "work")
        self.assertEqual(self.raw[-32:], hashlib.sha256(self.raw[:-32]).digest())

    def cli(self, *args, data=b""):
        return subprocess.check_output([BIN, *args], input=data, timeout=8)

    def test_roundtrip(self):
        path = self.root / "delta"
        self.cli("bundle", "create", self.a, "work", "--output", path)
        self.assertEqual(self.raw, path.read_bytes())
        summary = json.loads(self.cli("bundle", "inspect", data=self.raw))
        self.assertEqual(summary["ops"], dict(json=1, text=1, edge=1, bytes=1, vector=1, delete=1))
        before = self.b.read_bytes()
        args = ("bundle", "apply", self.b, path, "--create-branch", "candidate", "--if-head", "1")
        self.cli(*args, "--dry-run")
        self.assertEqual(before, self.b.read_bytes())
        self.cli(*args)
        gate = ("candidate", "--assert", "a:n>1", "--no-dangling-edges")
        plan = json.loads(self.cli("review", self.b, *gate))
        self.assertTrue(plan["ready"])
        self.cli("merge", self.b, *gate, "--if-head", "1", "--if-source", str(plan["theirs"]))
        for key in ["a", "b", "c", "@edge/a/link/b", "@vector/a"]:
            self.assertEqual(self.cli("get", self.a, key, "--raw", "--branch", "work"),
                             self.cli("get", self.b, key, "--raw"))
        self.cli("verify", self.b)

    @unittest.skipUnless(LIB.is_file(), "make bindings first")
    def test_guards(self):
        with Session(self.b) as session:
            for db in (Database(self.b), session):
                self.assertEqual(Database(self.a).bundle_create("work"), self.raw)
                before = self.b.read_bytes()
                bad = self.raw[:-33] + bytes([self.raw[-33] ^ 1]) + self.raw[-32:]
                for data in (bad, self.raw[:-1], self.raw + b"x"):
                    with self.assertRaises(BloodDBError):
                        db.bundle_inspect(data)
                    with self.assertRaises(BloodDBError):
                        db.bundle_apply(data, create_branch="never")
                with self.assertRaises(BloodDBError):
                    db.bundle_apply(self.raw, if_head=2)
                self.assertEqual(before, self.b.read_bytes())
            self.assertEqual(session.bundle_inspect(self.raw)["count"], 6)
            session.bundle_apply(self.raw, create_branch="new")
            self.assertEqual(session.get("c", "--branch", "new"), b"\0\xff")
            session.bundle_apply(self.raw)
            self.assertEqual(session.get("b"), "café".encode())
            with self.assertRaises(BloodDBError):
                session.bundle_apply(self.raw)
            session.put("after", "next")
        self.assertEqual(Database(self.b).get("after"), b"next")

    @unittest.skipUnless(LIB.is_file(), "make bindings first")
    def test_same_generation_wrong_state(self):
        db = Database(self.root / "different.bdb")
        db.execute("init", "--memory")
        db.put("old", {"different": True})
        with self.assertRaises(BloodDBError):
            db.bundle_apply(self.raw)
