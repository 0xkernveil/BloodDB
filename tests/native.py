"""Helpers for black-box native tests. No format inspection or product code."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BIN = Path(os.environ.get("BLOODDB_BIN", ROOT / "build/blooddb")).resolve()


def lines(items):
    return b"".join(json.dumps(item, ensure_ascii=False).encode() + b"\n" for item in items)


def records(raw):
    return [json.loads(row) for row in raw.split(b"\n") if row]


@unittest.skipUnless(BIN.is_file(), "build the native executable first")
class StoreCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.db = self.dir / "demo.bdb"
        self.call("init", self.db)

    def call(self, *args, data=b"", rc=0, error=None):
        proc = subprocess.run([BIN, *args], input=data, capture_output=True, timeout=60)
        detail = (args[:6], proc.stderr[:350], proc.stdout[:150])
        self.assertEqual(proc.returncode, rc, detail)
        if error:
            self.assertFalse(proc.stdout, detail)
            err = json.loads(proc.stderr)["error"]
            self.assertEqual(err["code"], error, detail)
            return err
        self.assertFalse(proc.stderr, detail)
        return proc.stdout

    def raw(self, op, *args, **kwargs):
        return self.call(op, self.db, *args, **kwargs)

    def result(self, op, *args, **kwargs):
        return json.loads(self.raw(op, *args, **kwargs))

    def fail_with(self, code, op, *args, rc=2, **kwargs):
        return self.raw(op, *args, error=code, rc=rc, **kwargs)

    def atomic(self, *items):
        return records(self.raw("batch", "--atomic", data=lines(items)))
