"""Versioned memory across ordinary KV, snapshots, merge, retention and recovery."""
import base64
import json
import math
import random
import struct

from native import StoreCase, lines, records


def f32(*values):
    return struct.pack(f"<{len(values)}f", *values)


def rounded(row):
    return struct.unpack(f"<{len(row)}f", f32(*row))


def cosine(x, y):
    dot = math.fsum(a*b for a, b in zip(x, y, strict=True))
    return dot / (math.sqrt(math.fsum(a*a for a in x)) * math.sqrt(math.fsum(b*b for b in y)))


class OptIn(StoreCase):
    def test_batch_distinguishes_repeated_fields_from_conflicting_values(self):
        self.db = self.dir / "memory.bdb"
        self.raw("init", "--memory")
        before = self.db.read_bytes()
        put = '{"op":"put","id":"a",'
        edge = '{"op":"edge","from":"a","relation":"r","to":"b",'
        repeated = [put + '"text":"x","text":"x"}', put + '"text":"x","te\\u0078t":"y"}',
                    put + '"base64":"AA==","base64":"AA=="}', put + '"doc":{},"doc":{}}',
                    '{"op":"vector","id":"a","vector":[1],"vector":[1]}',
                    edge + '"from":"c"}', edge + '"relation":"s"}', edge + '"to":"c"}']
        conflicting = [put + '"text":"x","doc":{}}', put + '"doc":{},"text":"x"}',
                       put + '"base64":"AA==","doc":{}}', put + '"text":"x","base64":"AA=="}']
        for code, rows in (("ERR_DUPLICATE_KEY", repeated), ("ERR_INVALID_ARG", conflicting)):
            for row in rows:
                with self.subTest(row=row):
                    self.fail_with(code, "batch", "--atomic", data=row.encode())
        self.assertEqual(self.db.read_bytes(), before)

    def test_existing_database_has_no_reserved_names(self):
        old = self.db.read_bytes()
        self.assertFalse(self.result("status")["memory"])
        self.fail_with("ERR_MEMORY_DISABLED", "vector", "search", "[1]")
        self.fail_with("ERR_MEMORY_DISABLED", "edge", "add", "x", "knows", "y")
        self.fail_with("ERR_MEMORY_DISABLED", "batch", "--atomic", data=lines([
            dict(op="vector", id="x", vector=[1])]))
        self.assertEqual(self.db.read_bytes(), old)
        self.raw("put", "x", "{}")
        self.raw("snapshot", "create", "base")
        upgraded = self.dir / "upgrade"
        self.raw("compact", "--output", upgraded, "--memory")
        self.assertTrue(json.loads(self.call("status", upgraded))["memory"])
        self.call("vector", upgraded, "put", "x", "[1,2]")
        self.call("get", upgraded, "x", "--snapshot", "base")
        self.call("verify", upgraded)
        self.raw("put", "@vector/x", "--type", "bytes", "--stdin", data=f32(1))
        self.raw("delete", "@vector/x")
        before = self.db.read_bytes()
        rejected = self.dir / "refuse"
        self.fail_with("ERR_RESERVED_KEY", "compact", "--output", rejected, "--memory")
        self.assertFalse(rejected.exists())
        self.assertEqual(self.db.read_bytes(), before)
        self.raw("verify")


class MemoryTests(StoreCase):
    def setUp(self):
        super().setUp()
        self.db = self.dir / "memory.bdb"
        self.call("init", self.db, "--memory")
        self.assertEqual(struct.unpack_from("<I", self.db.read_bytes(), 12)[0], 55)

    def test_atomic_memory_edit_scoped_snapshot_merge_and_restore(self):
        result = self.atomic(dict(op="put", id="a", doc={"name": "alpha"}),
                             dict(op="vector", id="a", vector=[1, 0, 0, 0]),
                             dict(op="vector", id="b", base64=base64.b64encode(f32(0, 1, 0, 0)).decode()),
                             {"op": "edge", "from": "a", "relation": "knows", "to": "b", "doc": {"p": 0.9}})
        self.assertEqual([x["rev"] for x in result], [1, 2, 3, 4])
        self.assertEqual(self.result("status")["commit"], 1)
        self.raw("snapshot", "create", "base")
        self.raw("branch", "create", "agent", "--snapshot", "base")
        flags = ["--branch", "agent"]
        self.raw("vector", "put", "a", "[0,0,-1,0]", *flags, "--if-head", "1")
        self.fail_with("ERR_HEAD_CHANGED", "edge", "remove", "a", "knows", "b", *flags, "--if-head", "1", rc=5)
        self.raw("edge", "remove", "a", "knows", "b", *flags)
        self.raw("vector", "delete", "b", *flags)
        self.assertNotEqual(self.result("vector", "get", "a")["vector"],
                            self.result("vector", "get", "a", *flags)["vector"])
        self.assertEqual(self.result("vector", "get", "a", *flags, "--rev", "3")["vector"], [1, 0, 0, 0])
        self.assertEqual(self.raw("vector", "get", "a", "--commit", "1", "--raw"), f32(1, 0, 0, 0))
        self.assertEqual(self.result("vector", "search", "--id", "b", "--snapshot", "base")["hits"][0]["id"], "b")
        self.fail_with("ERR_NOT_FOUND", "vector", "search", "--id", "b", *flags, rc=3)
        self.assertEqual(self.raw("edge", "list", "a", *flags), b"")
        self.assertEqual(self.result("edge", "list", "a", "--commit", "1")["properties"], {"p": 0.9})
        diff = self.result("diff", "main", "agent", "--values")
        self.assertEqual([r["id"] for r in diff["changes"]], ["@edge/a/knows/b", "@vector/a", "@vector/b"])
        self.raw("vector", "put", "a", "[0,0,1,0]")
        before = self.db.read_bytes()
        err = self.fail_with("ERR_CONFLICT", "merge", "agent", "--json-fields", rc=5)
        self.assertEqual([c["id"] for c in err["conflicts"]], ["@vector/a"])
        self.assertEqual(before, self.db.read_bytes())
        self.raw("merge", "agent", "--resolve", "@vector/a", "theirs")
        self.assertEqual(self.result("vector", "get", "a")["vector"], [0, 0, -1, 0])
        self.assertEqual(self.raw("edge", "list", "a"), b"")
        self.assertEqual(self.result("edge", "list", "a", "--snapshot", "base")["to"], "b")
        self.raw("restore", "@vector/b", "--rev", "3")
        self.raw("restore", "@edge/a/knows/b", "--rev", "4")
        self.assertEqual(self.result("vector", "search", "[0,1,0,0]", "--limit", "1")["hits"][0]["id"], "b")
        self.assertEqual(self.result("get", "a")["doc"], {"name": "alpha"})
        self.raw("verify")

    def test_direction_segment_encoding_and_property_merge(self):
        keys = [("a/b", "uses", "α"), ("a", "b/uses", "α"), ("a%2Fb", "uses", "α"),
                ("a/b", "uses", "β"), ("a/b", "uses-also", "β"), ("a/b", "λ%25", "a/b")]
        for x, r, y in keys:
            self.raw("edge", "add", x, r, y, '{\n"left": 1.2300, "right": 0\n}')
        actual = records(self.raw("edge", "list", "α", "--incoming"))
        self.assertEqual({(v["from"], v["relation"]) for v in actual}, {(x, r) for x, r, y in keys if y == "α"})
        self.assertEqual([v["to"] for v in records(self.raw("edge", "list", "a/b", "--relation", "uses"))], ["α", "β"])
        self.assertEqual(self.result("edge", "list", "a/b", "--relation", "λ%25", "--incoming")["from"], "a/b")
        self.raw("branch", "create", "worker")
        self.raw("edge", "add", *keys[0], '{"left":2,"right":0}')
        self.raw("edge", "add", *keys[0], '{"left":1.2300,"right":10}', "--branch", "worker")
        self.raw("merge", "worker", "--json-fields")
        self.assertEqual(self.result("get", "@edge/a%2Fb/uses/α")["doc"], {"left": 2, "right": 10})
        self.atomic({"op": "unedge", "from": "a/b", "relation": "uses", "to": "α"})
        self.assertEqual(self.result("edge", "list", "a/b", "--relation", "uses")["to"], "β")
        self.raw("verify")

    def test_invalid_input_never_reaches_a_commit(self):
        before = self.db.read_bytes()
        for bad in ["[]", "[0,-0]", "[null]", "[true]", '["1"]', "[[1]]", "[01]", "[1,]", "0",
                    "[NaN]", "[1e400,2]", "[1e39,1]", "[1e-46,2]", "[1e-600,2]", "[2]true"]:
            self.fail_with("ERR_INVALID_VECTOR", "vector", "put", "bad", bad)
            self.fail_with("ERR_INVALID_VECTOR", "vector", "search", "--stdin", data=bad.encode())
        for data in [b"", b"\0", f32(-0.), f32(math.nan, 1), f32(math.inf), f32(-math.inf, 2), b"abcde"]:
            self.fail_with("ERR_INVALID_VECTOR", "vector", "put", "bad", "--f32le", data=data)
            self.fail_with("ERR_INVALID_VECTOR", "put", "@vector/bad", "--type", "bytes", "--stdin", data=data)
        self.fail_with("ERR_LIMIT_EXCEEDED", "vector", "put", "x", "--f32le", data=f32(1)*16385)
        self.fail_with("ERR_LIMIT_EXCEEDED", "vector", "search", "[1]", "--limit", "1025")
        self.fail_with("ERR_LIMIT_EXCEEDED", "vector", "put", "ü"*125, "[1]")
        self.fail_with("ERR_INVALID_VECTOR", "put", "@vector/foo", "{}")
        self.fail_with("ERR_INVALID_VECTOR", "put", "@vector/", "--type", "bytes", "--stdin", data=f32(1))
        for key in ["@edge/a//b", "@edge/0/a/", "@edge/a/b/c/d", "@edge/x%2f/y/z", "@edge/a/%/b"]:
            self.fail_with("ERR_INVALID_EDGE", "put", key, "{}")
        self.fail_with("ERR_INVALID_EDGE", "put", "@edge/a/b/c", "--type", "text", "wrong type")
        for item, code in [(dict(op="vector", id="x", vector=[0, 0]), "ERR_INVALID_VECTOR"),
                           (dict(op="vector", id="x", base64="AAAA"), "ERR_INVALID_VECTOR"),
                           (dict(op="put", id="@vector/fake", text="bad"), "ERR_INVALID_VECTOR"),
                           (dict(op="edge", relation="x", to="x"), "ERR_INVALID_EDGE"),
                           (dict(op="put", id="x", vector=[1]), "ERR_INVALID_ARG")]:
            error = self.fail_with(code, "batch", "--atomic", data=lines([dict(op="put", id="good", doc={}), item]))
            self.assertEqual(error["line"], 2)
        self.assertEqual(self.db.read_bytes(), before)

    def test_cosine_rank_dimensions_extremes_and_ties(self):
        rng = random.Random(391)
        dimensions = [1, 3, 4, 5, 15, 16, 255, 257, 768, 1025]
        for dims in dimensions:
            items = [(f"{dims}/{i:03}", rounded([rng.uniform(-1, 1) for _ in range(dims)])) for i in range(75)]
            rng.shuffle(items)
            self.atomic(*(dict(op="vector", id=k, base64=base64.b64encode(f32(*v)).decode()) for k, v in items))
            query = items[13][1]
            expected = sorted(((cosine(query, v), k) for k, v in items), key=lambda h: (-h[0], h[1]))
            result = self.result("vector", "search", "--f32le", "--limit", "19", data=f32(*query))
            self.assertEqual(result["scanned"], 75)
            self.assertEqual(result["skipped_dimensions"], 75*dimensions.index(dims))
            self.assertEqual([x[1] for x in expected[:19]], [v["id"] for v in result["hits"]])
            for hit, (score, _) in zip(result["hits"], expected):
                self.assertAlmostEqual(hit["score"], score, delta=1e-5)
        for key in ["z", "é", "a", "b"]:
            self.raw("vector", "put", f"tie/{key}", "--stdin", data=b"[1,-1,1,-1]")
        top = self.result("vector", "search", "[1,-1,1,-1]", "--prefix", "tie/", "--limit", "2")
        self.assertEqual([h["id"] for h in top["hits"]], ["tie/a", "tie/b"])
        for hexbytes in ("01000000", "ffff7f7f"):
            raw = bytes.fromhex(hexbytes)*16384
            self.raw("vector", "put", "extreme", "--f32le", data=raw)
            self.assertEqual(self.raw("vector", "get", "extreme", "--raw"), raw)
            self.assertEqual(self.result("vector", "search", "--id", "extreme")["hits"][0]["score"], 1)
        self.raw("verify")

    def test_persistence_under_retention_transfer_and_repair(self):
        self.raw("vector", "put", "p", "[1,2]")
        self.raw("vector", "put", "p", "[2,1]")
        self.raw("edge", "add", "p", "likes", "q")
        self.atomic(dict(op="vector", id="q", vector=[1, 2]), dict(op="unvector", id="p"))
        target = self.dir / "packed"
        self.raw("compact", "--output", target, "--keep-last", "2")
        self.db = target
        self.assertEqual(struct.unpack_from("<I", self.db.read_bytes(), 12)[0], 63)
        self.fail_with("ERR_HISTORY_PRUNED", "search", "--text", "p", "--at", "3", rc=3)
        self.fail_with("ERR_HISTORY_PRUNED", "vector", "get", "p", "--rev", "3", rc=3)
        self.assertEqual(self.result("vector", "get", "p", "--rev", "4")["vector"], [2, 1])
        self.assertEqual(self.result("vector", "search", "[1,2]")["hits"][0]["id"], "q")
        self.assertEqual(self.result("edge", "list", "p")["to"], "q")
        self.raw("verify")
        output = self.dir / "archive"
        restored = self.dir / "loaded"
        self.raw("dump", "--output", output)
        self.call("load", restored, output)
        expected = self.db.read_bytes()
        self.assertEqual(restored.read_bytes(), expected)
        self.db.write_bytes(expected + b"TXN")
        self.raw("repair")
        self.assertEqual(self.db.read_bytes(), expected)
        self.raw("verify")
