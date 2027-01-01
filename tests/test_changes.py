import json
import os
from pathlib import Path
import select
import sys
import subprocess
import tempfile
import unittest

from bindings.python.blooddb import Database, Session, BloodDBError

LIB = Path("build") / ("libblooddb.dylib" if sys.platform == "darwin" else "libblooddb.so")
BIN = Path(os.environ.get("BLOODDB_BIN", "build/blooddb")).resolve()


class Changes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "feed.bdb"
        self.run_db("init", "--memory")

    def run_db(self, cmd, *args):
        return subprocess.check_output([BIN, cmd, self.path, *args], timeout=5)

    def test_follow(self):
        with subprocess.Popen([BIN, "changes", self.path, "--follow", "--poll-ms", "5",
                               "--max-events", "1", "--idle-ms", "2500"], stdout=subprocess.PIPE) as p:
            self.assertTrue(select.select([p.stdout], [], [], 3)[0])
            self.assertEqual(json.loads(p.stdout.readline())["cursor"], 0)
            self.run_db("put", "x", "{}")
            rows = list(map(json.loads, p.communicate(timeout=4)[0].splitlines()))
            self.assertEqual(p.returncode, 0)
            self.assertEqual((rows[0]["key"], rows[-1]["cursor"]), ("x", 1))

    def test_replacement_stops_feed(self):
        with subprocess.Popen([BIN, "changes", self.path, "--follow", "--poll-ms", "5",
                               "--idle-ms", "2000"], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            self.assertTrue(select.select([p.stdout], [], [], 3)[0])
            self.assertEqual(json.loads(p.stdout.readline())["cursor"], 0)
            replacement = self.path.with_suffix(".other")
            replacement.write_bytes(self.path.read_bytes())
            replacement.replace(self.path)
            out, diagnostic = p.communicate(timeout=4)
            self.assertEqual(out, b"")
            self.assertEqual(json.loads(diagnostic)["error"]["code"], "ERR_HEAD_CHANGED")

    @unittest.skipUnless(LIB.is_file(), "make bindings first")
    def test_scoped(self):
        self.run_db("branch", "create", "work")
        self.run_db("put", "hidden", "{}")
        self.run_db("vector", "put", "x", "[1]", "--branch", "work")
        self.run_db("edge", "add", "x", "to", "y", "--branch", "work")
        self.run_db("vector", "delete", "x", "--branch", "work")
        with Session(self.path) as session:
            for db in (Database(self.path), session):
                page = db.changes(branch="work", limit=1)
                self.assertEqual(page[0]["kind"], "vector")
                rest = db.changes(branch="work", since=page[-1]["cursor"], prefix="@")
                self.assertEqual(rest[0]["kind"], "edge")
                self.assertTrue(rest[1]["deleted"])
                with self.assertRaises(BloodDBError):
                    db.changes(branch="work", since=2)
            session.put("after", "safe")
            self.assertEqual(Database(self.path).get("after"), b"safe")
