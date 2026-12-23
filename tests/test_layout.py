"""Frozen 0.4.0 wire checks and bounds for packed format 2."""
import hashlib
import json
import random
import struct
import subprocess

from native import BIN, StoreCase, lines, records
from wire import header, sealed


def original_header():
    file = header(version=2, features=7)
    tag = struct.unpack_from("<I", file, 60)[0]
    slot = sealed(struct.pack("<4sIQQI32x", b"SUP2", tag, 0, 12288, tag))
    return file.ljust(4096, b"\0") + slot.ljust(4096, b"\0") * 2


def original_workload(binary, db):
    db.write_bytes(original_header())
    items = list(range(1700))
    random.Random(12).shuffle(items)
    for n in (0, 1):
        updates = lines(dict(op="put", id="x"+str(i), doc={"value": i+n}) for i in items)
        subprocess.run([binary, "--durability", "buffered", "batch", db], check=True, input=updates, capture_output=True)
    subprocess.run([binary, "snapshot", db, "create", "base"], check=True, capture_output=True)
    subprocess.run([binary, "verify", db], check=True, capture_output=True)
    return hashlib.sha256(db.read_bytes()).hexdigest()


class Layout(StoreCase):
    def test_build_040_golden_and_compact_upgrade(self):
        # Captured with the isolated 0.4.0 binary (commit 54ebbd0) on M4.
        self.assertEqual(original_workload(BIN, self.db), "5efc4bef181450aabfe7af356805b0c0b1b04efd7d15567199539b8ad43f49f3")
        self.assertEqual(self.result("status")["required_features"], 7)
        self.assertEqual(self.result("status")["tail_rows"], 3400 % 65)
        archive, copy = self.dir / "archive", self.dir / "copy"
        self.raw("dump", "--output", archive)
        self.call("load", copy, archive)
        self.assertEqual(copy.read_bytes(), self.db.read_bytes())
        self.db.write_bytes(copy.read_bytes() + b"TXN")
        self.raw("repair")
        self.assertEqual(copy.read_bytes(), self.db.read_bytes())
        packed = self.dir / "packed"
        self.raw("compact", "--output", packed)
        self.assertEqual(json.loads(self.call("status", packed))["required_features"], 39)
        self.assertEqual(self.raw("scan", "--snapshot", "base"), self.call("scan", packed, "--snapshot", "base"))
        self.call("verify", packed)

    def test_exact_row_budget_and_unrelated_branches_in_prefetched_tail(self):
        updates = [dict(op="put", id=f"k/{i:03}", text="a"*840) for i in range(512)]
        self.call("--durability", "buffered", "batch", self.db, data=lines(updates))
        old = self.result("status")
        self.assertEqual(old["tail_rows"], 512)
        self.assertLessEqual(old["tail_bytes"], 524288)
        self.assertEqual(self.result("get", "k/000")["text"], "a"*840)
        self.raw("snapshot", "create", "full")
        self.raw("branch", "create", "other")
        self.raw("put", "k/000", "{}")
        self.assertEqual(self.result("status")["tail_rows"], 0)
        self.raw("put", "k/000", "--type", "text", "other", "--branch", "other")
        self.assertEqual(self.result("get", "k/000", "--branch", "other")["text"], "other")
        self.assertEqual(self.result("get", "k/000", "--snapshot", "full")["text"], "a"*840)
        for i in range(8):
            self.raw("put", "active", json.dumps({"n": i}))
            self.raw("put", "large", "--type", "bytes", "--stdin", "--branch", "other", data=b"abc"*190000)
        self.assertEqual(self.result("get", "active")["doc"], {"n": 7})
        self.assertEqual(self.result("get", "active", "--rev", "515")["doc"], {"n": 0})
        self.assertEqual(len(records(self.raw("scan", "--keys", "--snapshot", "full"))), 512)
        self.raw("verify")
