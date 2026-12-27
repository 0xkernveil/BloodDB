"""Regression, review and format-2 branch isolation across native entry points."""
import json
import math
import struct
import sys
import unittest

from native import ROOT, StoreCase, lines

sys.path.insert(0, str(ROOT / "bindings/python"))
from blooddb import BloodDBError, Database, Session

LIB = ROOT / ("build/libblooddb.dylib" if sys.platform == "darwin" else "build/libblooddb.so")


class Analysis(StoreCase):
    def setUp(self):
        super().setUp()
        self.db = self.dir / "memory.bdb"
        self.raw("init", "--memory")

    def test_case_folding_and_rank_union(self):
        word = "\u041f\u0420\u0418\u0412\u0415\u0422\u0401 CAF\u00c9"
        self.atomic(dict(op="put", id="a", text=word), dict(op="put", id="b", doc={"one": word}),
                    dict(op="put", id="c", text=word), dict(op="put", id="z", text=word))
        self.raw("snapshot", "create", "base")
        self.raw("put", "b", word.lower() + " " + word, "--type", "text")
        self.raw("delete", "c")
        before = self.db.read_bytes()
        args = ["--text", word.lower(), "--limit", "3"]
        result = self.result("search-diff", "--from", "snapshot:base", "--to", "branch:main", *args)
        self.assertEqual(result["summary"], dict(entered=1, exited=1, moved_up=1, moved_down=1, unchanged=0))
        self.assertEqual([(h["id"], h["rank_delta"]) for h in result["results"]],
                         [("b", 1), ("a", -1), ("z", None), ("c", None)])
        mid = self.result("search-diff", "--from", "rev:2", "--to", "rev:3", *args)
        self.assertEqual(mid["summary"]["entered"], 1)
        self.assertEqual(mid["results"][2]["id"], "c")
        self.assertEqual(self.db.read_bytes(), before)
        for selector in ("main", "branch:", "branch:main:bad", "snapshot:missing", "rev:0", "rev:7", "rev:-1"):
            self.fail_with("ERR_INVALID_ARG", "search-diff", "--from", selector, "--to", "rev:2", *args)

    def test_hybrid_scores_match_search(self):
        self.atomic(dict(op="put", id="a", text="tag"), dict(op="vector", id="b", vector=[1, 0]))
        self.raw("branch", "create", "dev")
        self.raw("vector", "put", "a", "[0,1]", "--branch", "dev")
        result = self.result("search-diff", "--text", "tag", "--from", "branch:main", "--to", "branch:dev",
                             "--vector-f32le-stdin", data=struct.pack("<ff", 1, 0))
        for side, branch in (("from", "main"), ("to", "dev")):
            hits = self.result("search", "--text", "tag", "--vector", "[1,0]", "--branch", branch)["hits"]
            for row in result["results"]:
                hit = hits[row[side + "_rank"] - 1]
                self.assertEqual(hit["id"], row["id"])
                for key in ("score", "text_rank", "vector_rank"):
                    self.assertEqual(hit[key], row[side + "_" + key])

    def test_bisect_multiple_regressions_and_window(self):
        self.raw("put", "a", "hit", "--type", "text")
        self.raw("branch", "create", "other")
        self.raw("delete", "a")
        self.raw("put", "a", "hit", "--type", "text")
        self.raw("put", "unused", "{}", "--branch", "other")
        self.atomic(dict(op="put", id="a", text="miss"), dict(op="vector", id="a", vector=[1]),
                    {"op": "edge", "from": "a", "relation": "link", "to": "b/c"})
        args = ("bisect", "--text", "hit", "--expect", "a", "--top", "1")
        r = self.result(*args)
        self.assertFalse(r["monotonic"])
        self.assertEqual([x["type"] for x in r["transitions"]], ["regressed", "recovered", "regressed"])
        self.assertEqual(r["culprit_rev"], 7)
        self.assertEqual(r["culprit_changes"]["documents"]["updated"], ["a"])
        self.assertEqual(r["culprit_changes"]["vectors"]["added"], ["a"])
        self.assertEqual(r["culprit_changes"]["edges"]["added"], ["@edge/a/link/b%2Fc"])
        self.assertIsNone(self.result(*args, "--to", "3")["culprit_rev"])
        self.assertTrue(self.result(*args, "--branch", "other")["passing"])
        window = self.result(*args, "--max-steps", "2")
        self.assertEqual((window["steps"], window["truncated"], window["monotonic"]), (2, True, True))
        for n in ("0", "1025", "18446744073709551616", "1.5", "+2"):
            self.fail_with("ERR_INVALID_ARG", *args, "--max-steps", n)
            self.fail_with("ERR_INVALID_ARG", *args[:-1], n)

    def test_eval_scores_file_stdin_and_gate(self):
        self.atomic(dict(op="put", id="a", text="tag"), dict(op="put", id="b", text="tag"))
        self.raw("snapshot", "create", "start")
        self.raw("delete", "b")
        suite = lines([dict(id="q", text="tag", relevant=["b", "z"], k=2),
                       dict(id="r", text="tag", relevant=["a"], vector=[1])])
        path = self.dir / "suite.jsonl"
        path.write_bytes(suite)
        args = ("eval", "--compare", "snapshot:start", "branch:main", "--k", "1")
        result = self.result(*args, "--suite", path)
        self.assertEqual(self.result(*args, "--suite-stdin", data=suite), result)
        self.assertAlmostEqual(result["aggregate"]["delta_mrr"], -0.25)
        self.assertAlmostEqual(result["aggregate"]["delta_recall"], -0.25)
        self.assertAlmostEqual(result["queries"][0]["from"]["ndcg"], 1 / (1 + math.log2(3)))
        failure = self.fail_with("ERR_REGRESSION", *args, "--suite-stdin", "--fail-on-regression", rc=1, data=suite)
        self.assertEqual(failure["report"], result)

    def test_suite_bounds_and_mixed_changes(self):
        self.raw("put", "a", "cat", "--type", "text")
        self.raw("put", "a", "dog", "--type", "text")
        args = ("eval", "--compare", "rev:1", "rev:2", "--suite-stdin", "--fail-on-regression")
        queries = [dict(id=str(n), text="cat" if n % 2 else "dog", relevant=["a"]) for n in range(257)]
        self.fail_with("ERR_LIMIT_EXCEEDED", *args, data=lines(queries))
        self.fail_with("ERR_LIMIT_EXCEEDED", *args, data=b" " * 1048577)
        result = self.result(*args, data=lines(queries[:2]))
        self.assertFalse(result["regressed"])
        self.assertTrue(result["queries"][0]["improved"])
        self.assertTrue(result["queries"][1]["regressed"])

    def test_invalid_suites(self):
        args = ("eval", "--compare", "branch:main", "branch:main", "--suite-stdin")
        q = b'{"id":"q","relevant":["a"],"text":"tag"}'
        for data in [b"", b"\n", q+b"junk", q+b"\n"+q, q.replace(b"tag", b"\\u0000"),
                     q.replace(b'"a"', b'"a","a"'), q.replace(b'tag', b'\xff'),
                     *(q[:-1]+b","+extra+b"}" for extra in (
                         b'"k":true', b'"k":1.0', b'"k":0', b'"k":1025', b'"id":"two"', b'"path":"x"',
                         b'"vector":[NaN]', b'"vector":[1e999]', b'"vector":[false]', b'"vector":[1e-99]'))]:
            with self.subTest(data=data):
                self.raw(*args, data=data, rc=2, error=self._expected_error(data))

    @staticmethod
    def _expected_error(data):
        if b"1e999" in data or b"NaN" in data or b"\xff" in data or data.endswith(b"junk") or data == b"\n":
            return "ERR_INVALID_JSON"
        if b'"id":"two"' in data:
            return "ERR_DUPLICATE_KEY"
        if b'"vector"' in data:
            return "ERR_INVALID_VECTOR"
        return "ERR_INVALID_ARG"

    def test_review_and_selective_merge(self):
        self.atomic(dict(op="put", id="c", doc={"p": 0, "q": 0}), dict(op="put", id="a", text="old"),
                    dict(op="vector", id="a", vector=[1]))
        self.raw("branch", "create", "agent")
        self.raw("put", "c", '{"p":1,"q":1}')
        edits = [dict(op="put", id="a", text="new"), dict(op="put", id="c", doc={"p": 2, "q": 2}),
                 dict(op="put", id="b/x", text="added"), dict(op="vector", id="b/x", vector=[1]),
                 {"op": "edge", "from": "a", "relation": "link", "to": "b/x"}]
        self.raw("batch", "--atomic", "--branch", "agent", data=lines(edits))
        before = self.db.read_bytes()
        report = self.result("review", "agent", "--into", "main", "--protect", "b/", "--protect", "unused")
        self.assertEqual(report["verdict"], "BLOCKED")
        self.assertEqual(report["protected_modifications"], ["@edge/a/link/b%2Fx", "@vector/b/x", "b/x"])
        self.assertEqual(report["documents"]["conflicts"][0]["fields"], ["p", "q"])
        self.assertEqual(report["vectors"]["stale_embeddings"], ["a"])
        args = ("merge", "agent", "--json-fields", "--if-head", str(report["ours"]),
                "--if-source-head", str(report["theirs"]))
        self.fail_with("ERR_CONFLICT", *args, "--exclude", "a", rc=5)
        self.fail_with("ERR_INVALID_ARG", *args, "--only", "a", "--exclude", "c")
        self.fail_with("ERR_INVALID_ARG", *args, "--only", "")
        self.assertEqual(self.result(*args, "--only", "b/x", "--preview")["changes"], 3)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(self.result(*args, "--only", "b/x")["changes"], 3)
        self.fail_with("ERR_HEAD_CHANGED", *args, "--only", "a", rc=5)
        self.assertEqual(self.result("merge", "agent", "--exclude", "c")["changes"], 1)
        self.assertEqual(self.result("merge", "agent", "--theirs")["changes"], 1)
        self.assertTrue(self.result("verify")["ok"])

    def test_stale_review_and_field_resolution(self):
        self.atomic(dict(op="put", id="a", doc={"x": 0, "y": 0}), dict(op="vector", id="a", vector=[1]))
        self.raw("branch", "create", "work")
        self.raw("put", "a", '{"x":1,"y":0}', "--branch", "work")
        self.assertEqual(self.result("review", "work")["verdict"], "REVIEW_REQUIRED")
        self.raw("vector", "put", "a", "[2]", "--branch", "work")
        self.assertEqual(self.result("review", "work")["verdict"], "CLEAN")
        self.raw("put", "a", '{"x":0,"y":1}')
        conflict = self.result("review", "work")["documents"]["conflicts"][0]
        self.assertEqual(conflict["fields"], [])
        self.assertTrue(conflict["auto_mergeable"])
        self.fail_with("ERR_HEAD_CHANGED", "merge", "work", "--only", "a", "--if-source-head", "0", rc=5)
        self.raw("merge", "work", "--only", "a", "--json-fields")
        self.assertEqual(self.result("get", "a")["doc"], {"x": 1, "y": 1})
        self.assertEqual(self.result("review", "work")["vectors"]["updated"], [])

    @unittest.skipUnless(LIB.exists(), "build the native ABI first")
    def test_python_abi_and_session(self):
        for cls in (Database, Session):
            db = cls(self.db, lock_timeout_ms=50)
            if cls is Session:
                self.addCleanup(db.close)
            source = cls.__name__
            db.put("d", "hit")
            db.result("branch", "create", source)
            db.put("d", "miss", "--branch", source)
            views = ("branch:main", "branch:" + source)
            report = db.review(source, protect=["d"])
            self.assertEqual(report["verdict"], "BLOCKED")
            self.assertEqual(db.search_diff(*views, text="hit")["summary"]["exited"], 1)
            self.assertFalse(db.bisect(text="hit", top=1, expect="d", branch=source)["passing"])
            with self.assertRaises(BloodDBError) as err:
                db.eval([dict(id="q", text="hit", relevant=["d"])], compare=views, fail_on_regression=True)
            self.assertTrue(err.exception.error["report"]["regressed"])
            self.assertEqual(db.get("d"), b"hit")
            db.merge(source, only=["d"], if_head=report["ours"], if_source_head=report["theirs"])
            self.assertEqual(db.get("d"), b"miss")
