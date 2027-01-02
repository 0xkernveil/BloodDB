"""Format 2 view export. PyArrow independently decodes Thrift and all data pages."""
from io import BytesIO
import json
import unittest

from native import StoreCase

try:
    import pyarrow.parquet as pq
except ImportError:
    pq = None


class Parquet(StoreCase):
    def export(self, *args):
        before = self.db.read_bytes()
        raw = self.raw("export", "--format", "parquet", *args)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(raw[:4], b"PAR1")
        self.assertEqual(raw[-4:], b"PAR1")
        n = int.from_bytes(raw[-8:-4], "little")
        self.assertTrue(0 < n <= len(raw) - 12)
        footer = raw[-8-n:-8]
        for field in (b"id", b"rev", b"type", b"doc", b"text", b"bytes", b"blooddb.commit"):
            self.assertIn(field, footer)
        return raw

    def test_empty_and_invalid(self):
        raw = self.export()
        if pq:
            self.assertEqual(pq.ParquetFile(BytesIO(raw)).metadata.num_rows, 0)
        for args in [("--all-revisions",), ("--format", "jsonl"), ("--at", "0")]:
            self.fail_with("ERR_INVALID_ARG", "export", "--format", "parquet", *args)

    @unittest.skipUnless(pq, "optional independent PyArrow reader")
    def test_snapshot_schema_and_row_groups(self):
        self.db = self.dir / "memory.bdb"
        self.raw("init", "--memory")
        docs = [dict(op="put", id=f"d/{i:04}", doc={"i": i}) for i in range(1100)]
        self.atomic(*docs, dict(op="put", id="a", text="café"), dict(op="put", id="b", base64="AP8="),
                    dict(op="vector", id="a", vector=[1]), {"op": "edge", "from": "a", "to": "b", "relation": "r"})
        self.raw("delete", "d/0010")
        self.raw("put", "d/0000", '{"x":1.2300}')
        self.raw("put", "d/0000x", "--type", "text", "--stdin", data=b"")
        pin = self.result("snapshot", "create", "base")
        self.raw("branch", "create", "draft")
        self.raw("delete", "a", "--branch", "draft")
        self.raw("delete", "b")
        f = pq.ParquetFile(BytesIO(self.export("--snapshot", "base")))
        self.assertEqual(f.schema.names, ["id", "rev", "type", "doc", "text", "bytes"])
        self.assertEqual([f.schema.column(i).max_definition_level for i in range(6)], [0, 0, 0, 1, 1, 1])
        self.assertEqual(str(f.schema_arrow.field("rev").type), "uint64")
        self.assertEqual(str(f.schema.column(3).logical_type), "JSON")
        self.assertEqual(f.metadata.metadata[b"blooddb.snapshot"], b"base")
        self.assertEqual(int(f.metadata.metadata[b"blooddb.commit"]), pin["commit"])
        self.assertEqual(int(f.metadata.metadata[b"blooddb.rev"]), pin["rev"])
        self.assertEqual([f.metadata.row_group(i).num_rows for i in range(f.num_row_groups)], [512, 512, 78])
        rows = f.read().to_pylist()
        self.assertEqual(rows[0], dict(id="a", rev=1101, type="text", doc=None, text="café", bytes=None))
        self.assertEqual(rows[1], dict(id="b", rev=1102, type="bytes", doc=None, text=None, bytes=b"\0\xff"))
        self.assertEqual(rows[2]["doc"], '{"x":1.2300}')
        self.assertEqual(rows[3]["text"], "")
        self.assertEqual([json.loads(r["doc"])["i"] for r in rows[4:]], [i for i in range(1, 1100) if i != 10])
        draft = pq.ParquetFile(BytesIO(self.export("--branch", "draft")))
        self.assertEqual(draft.metadata.metadata[b"blooddb.branch"], b"draft")
        self.assertEqual(draft.read().to_pylist(), rows[1:])
        commit = pq.ParquetFile(BytesIO(self.export("--commit", str(pin["commit"]))))
        self.assertEqual(commit.read().to_pylist(), rows)
        prior = pq.ParquetFile(BytesIO(self.export("--prefix", "d/", "--at", "12")))
        self.assertEqual([row["rev"] for row in prior.read().to_pylist()], list(range(1, 13)))

    @unittest.skipUnless(pq, "optional independent PyArrow reader")
    def test_metadata_predicates(self):
        self.atomic(*(dict(op="put", id=f"d/{i}", doc={"n": i}) for i in range(6)), dict(op="put", id="t", text="n"))
        self.assertNotIn(b"blooddb.where", self.export())
        f = pq.ParquetFile(BytesIO(self.export("--where", "n>=2", "--where", "n!=4", "--at", "5")))
        self.assertEqual(json.loads(f.metadata.metadata[b"blooddb.where"]), ["n>=2", "n!=4"])
        self.assertEqual(f.read()["id"].to_pylist(), ["d/2", "d/3"])

    @unittest.skipUnless(pq, "optional independent PyArrow reader")
    def test_payload_budget(self):
        for key in "abc":
            self.raw("put", key, "--type", "bytes", "--stdin", data=key.encode() * 2100000)
        f = pq.ParquetFile(BytesIO(self.export()))
        self.assertEqual(f.num_row_groups, 3)
        self.assertEqual(f.read()["bytes"].to_pylist(), [k.encode() * 2100000 for k in "abc"])
