import json
import random

from native import StoreCase, lines, records


class MergeTests(StoreCase):
    def test_conflicts_no_partial_writes_and_retry(self):
        self.atomic(dict(op="put", id="a", doc={"one": 1}),
                    dict(op="put", id="b", text="before"),
                    dict(op="put", id="d", base64="AAE="))
        self.raw("branch", "create", "work")
        self.raw("snapshot", "create", "base")
        self.atomic(dict(op="put", id="a", doc={"one": 9}),
                    dict(op="delete", id="b"),
                    dict(op="put", id="d", base64="Af8="))
        changes = [dict(op="put", id="a", doc={"one": 2}),
                   dict(op="put", id="b", text="after"),
                   dict(op="put", id="c", text="source only"),
                   dict(op="put", id="d", base64="AwQ=")]
        self.raw("batch", "--branch", "work", "--atomic", data=lines(changes))
        before = self.db.read_bytes()
        preview = self.result("merge", "work", "--dry-run")
        self.assertEqual(preview["changes"], 1)
        self.assertEqual([x["id"] for x in preview["conflicts"]], ["a", "b", "d"])
        self.assertIsNone(preview["conflicts"][1]["ours"])
        error = self.fail_with("ERR_CONFLICT", "merge", "work", rc=5)
        self.assertEqual(error["conflicts"], preview["conflicts"])
        self.fail_with("ERR_INVALID_ARG", "merge", "work", "--resolve", "z", "theirs")
        self.assertEqual(self.db.read_bytes(), before)
        result = self.result("merge", "work", "--resolve", "b", "ours", "--theirs")
        self.assertEqual((result["resolved"], result["changes"]), (3, 3))
        self.assertEqual(self.result("get", "a")["doc"], {"one": 2})
        self.assertEqual(self.raw("get", "d", "--raw"), b"\x03\x04")
        self.assertEqual(self.raw("get", "d", "--raw", "--snapshot", "base"), b"\x00\x01")
        self.fail_with("ERR_NOT_FOUND", "get", "b", rc=3)
        self.assertEqual(self.result("get", "c")["text"], "source only")
        log = records(self.raw("log"))
        self.assertEqual(log[0]["parents"], [preview["ours"], preview["theirs"]])
        self.assertEqual([x["commit"] for x in log], [6, 5, 4, 1])
        after = self.db.read_bytes()
        self.assertTrue(self.result("merge", "work")["up_to_date"])
        self.assertEqual(self.db.read_bytes(), after)
        self.raw("put", "a", '{"one":3}', "--branch", "work")
        self.assertEqual(self.result("merge", "work")["base"], preview["theirs"])
        self.assertEqual(self.result("get", "a")["doc"], {"one": 3})
        self.raw("verify")

    def test_field_policy_preserves_scalar_lexemes_and_conflicts_on_nested_changes(self):
        self.raw("put", "k", r'{"a":1,"b":2,"c":[3],"d":null}')
        self.raw("branch", "create", "b")
        self.raw("put", "k", r'{"a":1.2300,"b":2,"c":[3]}')
        self.raw("put", "k", r'{"a":1,"\u0062":-0,"c":[3],"d":null,"x":"ok"}', "--branch", "b")
        self.fail_with("ERR_CONFLICT", "merge", "b", rc=5)
        self.raw("merge", "b", "--json-fields")
        self.assertEqual(self.raw("get", "k", "--raw"), b'{"a":1.2300,"b":-0,"c":[3],"x":"ok"}')
        self.raw("branch", "create", "second")
        self.raw("put", "k", r'{"c":{"left":1}}')
        self.raw("put", "k", r'{"c":{"right":1}}', "--branch", "second")
        self.fail_with("ERR_CONFLICT", "merge", "second", "--json-fields", rc=5)
        self.raw("verify")

    def test_equal_values_advance_ancestry_without_a_phantom_revision(self):
        self.raw("branch", "create", "b")
        self.raw("put", "a", "{}", "--branch", "b")
        self.raw("put", "a", "{}")
        m = self.result("merge", "b")
        self.assertEqual(m["changes"], 0)
        self.assertFalse(m["up_to_date"])
        self.assertEqual(self.result("status")["latest_rev"], 2)
        self.assertEqual(self.result("merge", "b")["commit"], m["commit"])
        self.raw("verify")

    def test_merge_guards_both_reviewed_heads(self):
        self.raw("branch", "create", "work")
        self.raw("put", "x", "{}", "--branch", "work")
        preview = self.result("merge", "work", "--dry-run")
        self.raw("put", "y", "{}", "--branch", "work")
        data = self.db.read_bytes()
        e = self.fail_with("ERR_HEAD_CHANGED", "merge", "work", "--if-source", str(preview["theirs"]),
                           "--if-head", str(preview["ours"]), rc=5)
        self.assertEqual(e["source"], "work")
        self.assertEqual(data, self.db.read_bytes())
        m = self.result("merge", "work", "--if-source", str(e["actual"]), "--if-head", "0")
        self.assertEqual(m["changes"], 2)

    def test_scoped_merge_and_compare_and_swap(self):
        self.raw("branch", "create", "worker")
        self.raw("put", "a", "{}", "--branch", "worker", "--if-head", "0")
        head = self.result("log", "--branch", "worker", "--limit", "1")["commit"]
        before = self.db.read_bytes()
        error = self.fail_with("ERR_HEAD_CHANGED", "put", "b", "{}", "--if-head", "0", "--branch", "worker", rc=5)
        self.assertEqual(error["actual"], head)
        self.assertEqual(self.db.read_bytes(), before)
        self.raw("put", "c", "{}")
        self.raw("merge", "main", "--branch", "worker", "--if-head", str(head))
        self.assertEqual(self.result("get", "c", "--branch", "worker")["doc"], {})
        self.fail_with("ERR_NOT_FOUND", "get", "a", rc=3)
        self.assertEqual(self.result("status")["branch"], "main")
        self.raw("verify")

    def test_criss_cross_requires_a_real_maximal_base(self):
        self.raw("put", "z", "{}")
        self.raw("branch", "create", "r")
        self.raw("put", "a", "{}")
        left = self.result("status")["commit"]
        self.raw("put", "b", "{}", "--branch", "r")
        right = self.result("log", "--branch", "r", "--limit", "1")["commit"]
        self.raw("branch", "create", "left-old")
        self.raw("merge", "r")
        self.raw("merge", "left-old", "--branch", "r")
        old = self.db.read_bytes()
        e = self.fail_with("ERR_AMBIGUOUS_BASE", "merge", "r", rc=5)
        self.assertEqual(set(e["bases"]), {left, right})
        self.fail_with("ERR_INVALID_ARG", "merge", "r", "--base", "1")
        self.assertEqual(self.db.read_bytes(), old)
        self.assertEqual(self.result("merge", "r", "--base", str(left))["base"], left)
        self.raw("verify")

    def test_random_three_way_decisions(self):
        rng = random.Random(211)
        for i in range(18):
            branch = f"work{i}"
            self.raw("branch", "create", branch)
            base = {r["id"]: r["text"] for r in records(self.raw("scan"))}
            ours, theirs = base.copy(), base.copy()
            for name, state in [("main", ours), (branch, theirs)]:
                items = []
                for _ in range(20):
                    key = f"k{rng.randrange(25)}"
                    if key in state and not rng.randrange(3):
                        del state[key]
                        items.append(dict(op="delete", id=key))
                    else:
                        state[key] = str(rng.randrange(10))
                        items.append(dict(op="put", id=key, text=state[key]))
                self.raw("batch", "--atomic", "--branch", name, data=lines(items))
            choose = rng.choice(["ours", "theirs"])
            expected, conflicts = {}, []
            for key in sorted(set(base) | set(ours) | set(theirs)):
                a, b, c = base.get(key), ours.get(key), theirs.get(key)
                if a != b and a != c and b != c:
                    conflicts.append(key)
                    value = b if choose == "ours" else c
                else:
                    value = c if a == b else b
                if value is not None:
                    expected[key] = value
            preview = self.result("merge", branch, "--dry-run")
            self.assertEqual([r["id"] for r in preview["conflicts"]], conflicts)
            self.raw("merge", branch, "--" + choose)
            actual = {r["id"]: r["text"] for r in records(self.raw("scan"))}
            self.assertEqual(actual, expected)
            self.raw("branch", "drop", branch)
        self.raw("verify")


class CompactTests(StoreCase):
    def test_repack_preserves_branches_merges_and_snapshots(self):
        self.call("--durability", "buffered", "batch", self.db,
                  data=lines(dict(op="put", id="a", doc={"i": i}) for i in range(80)))
        self.raw("branch", "create", "b")
        self.raw("snapshot", "create", "snap")
        self.raw("put", "other", "--type", "text", "payload", "--branch", "b")
        self.raw("put", "a", '{"n":1.2300}')
        self.raw("merge", "b")
        self.raw("index", "create", "--field", "n")
        original = self.db.read_bytes()
        dst = self.dir / "packed"
        self.fail_with("ERR_PINNED", "compact", "--output", dst, "--keep-last", "1", rc=5)
        self.assertFalse(dst.exists())
        report = self.result("compact", "--output", dst)
        self.assertLess(report["bytes"], report["source_bytes"])
        self.assertEqual(self.db.read_bytes(), original)
        self.assertNotEqual(original[17:33], dst.read_bytes()[17:33])
        for flags in ([], ["--snapshot", "snap"], ["--branch", "b"]):
            args = ["--format", "jsonl", "--all-revisions", *flags]
            self.assertEqual(self.raw("export", *args), self.call("export", dst, *args))
        self.assertTrue(json.loads(self.call("merge", dst, "b"))["up_to_date"])
        self.assertIn(b"1.2300", self.call("find", dst, "--field", "n", "--eq", "1.2300"))
        self.call("verify", dst)
        self.fail_with("ERR_ALREADY_EXISTS", "compact", "--output", dst)

    def test_retention_anchors_tombstones_and_watermark(self):
        self.raw("put", "live", "--type", "text", "permanent")
        self.raw("put", "dead", "{}")
        self.raw("delete", "dead")
        for i in range(10):
            self.raw("put", "mutable", json.dumps({"n": i}))
        self.raw("branch", "create", "discarded")
        self.raw("put", "extra", "{}", "--branch", "discarded")
        self.raw("branch", "drop", "discarded")
        self.raw("index", "create", "--field", "n")
        dst = self.dir / "retained"
        report = self.result("compact", "--output", dst, "--keep-last", "4")
        self.assertEqual((report["retained_from"], report["latest_rev"], report["kept_rows"]), (11, 14, 5))
        self.assertEqual(self.call("get", dst, "live", "--rev", "11", "--raw"), b"permanent")
        self.call("get", dst, "dead", rc=3, error="ERR_NOT_FOUND")
        self.call("get", dst, "mutable", "--rev", "10", rc=3, error="ERR_HISTORY_PRUNED")
        self.call("restore", dst, "mutable", "--rev", "9", rc=3, error="ERR_HISTORY_PRUNED")
        self.assertEqual(json.loads(self.call("get", dst, "mutable", "--rev", "11"))["doc"], {"n": 7})
        self.assertEqual(json.loads(self.call("put", dst, "new", "{}"))["rev"], 15)
        self.call("verify", dst)
        archive = self.dir / "dump"
        loaded = self.dir / "loaded"
        self.call("dump", dst, "--output", archive)
        self.call("load", loaded, archive)
        self.assertEqual(dst.read_bytes(), loaded.read_bytes())
        again = self.dir / "again"
        self.assertEqual(json.loads(self.call("compact", dst, "--output", again))["kept_rows"], 6)
        self.call("verify", again)
