import fcntl
import json
import os
from pathlib import Path
import select
import sys
import subprocess
import tempfile
import time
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

    def test_idle_starts_after_filtered_backlog(self):
        self.run_db("put", "match", "{}")
        self.run_db("put", "other", "{}")
        # Make the original idle deadline expire during the first lock wait.
        # Neither the matching page with more=true nor the empty final page
        # may leave that expired deadline in effect.
        with self.path.open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with subprocess.Popen([BIN, "--lock-timeout-ms", "2000", "changes", self.path,
                                   "--follow", "--prefix", "match", "--limit", "1",
                                   "--idle-ms", "150"], stdout=subprocess.PIPE) as p:
                time.sleep(0.2)
                fcntl.flock(lock, fcntl.LOCK_UN)
                self.assertTrue(select.select([p.stdout], [], [], 3)[0])
                self.assertEqual(json.loads(p.stdout.readline())["key"], "match")
                self.assertTrue(json.loads(p.stdout.readline())["more"])
                self.assertEqual(json.loads(p.stdout.readline()),
                                 dict(cursor=2, branch="main", count=0, more=False))
                start = time.monotonic()
                self.assertEqual(p.wait(timeout=3), 0)
                self.assertGreaterEqual(time.monotonic() - start, 0.135)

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
