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

    def test_bisect_reuses_only_unchanged_rows_and_preserves_shared_revision_steps(self):
        self.atomic(*(dict(op="put", id=f"p/{i:03}", text="fixed") for i in range(600)))
        self.raw("put", "p/002", "target", "--type", "text")
        self.raw("index", "create", "--field", "n")
        self.raw("put", "p/002", "other", "--type", "text")
        self.raw("put", "p/002", "target", "--type", "text")
        self.raw("delete", "p/002")
        report = self.result("bisect", "--text", "target", "--prefix", "p/", "--expect", "p/002", "--top", "1")
        self.assertEqual(report["steps"], 6)
        self.assertEqual([(t["from_commit"], t["to_commit"]) for t in report["transitions"]],
                         [(1, 2), (3, 4), (4, 5), (5, 6)])
        self.assertEqual(report["culprit_rev"], 604)
        self.assertEqual(report["culprit_changes"]["documents"]["deleted"], ["p/002"])

    def test_bisect_interleaved_edits_cross_fold_and_partial_window(self):
        # Four further edits fit in the inherited 508-row tail. The next
        # one folds it into the tree. Unrelated main edits interleave them.
        self.atomic(*(dict(op="put", id=f"z/{i:03}", doc={"n": i}) for i in range(507)),
                    dict(op="put", id="focus", doc={"body": "keyword", "show": True}))
        self.raw("branch", "create", "worker")
        points = [(1, 508, True)]
        for i in range(10):
            self.raw("put", "focus", '{"body":"main"}')
            self.raw("put", "focus", json.dumps({"body": "keyword", "show": bool(i % 2)}),
                     "--branch", "worker")
            points.append((4 + 2 * i, 510 + 2 * i, bool(i % 2)))
        before = self.db.read_bytes()
        args = ("bisect", "--branch", "worker", "--text", "keyword", "--expect", "focus",
                "--top", "1", "--where", "show=true")
        for extra, selected in (((), points), (("--max-steps", "7"), points[-7:]),
                                (("--from", "512", "--to", "522"), points[2:8])):
            report = self.result(*args, *extra)
            self.assertEqual(report["steps"], len(selected))
            expected = [(a[0], b[0], a[1], b[1], "recovered" if b[2] else "regressed")
                        for a, b in zip(selected, selected[1:])]
            self.assertEqual([(t["from_commit"], t["to_commit"], t["from_rev"], t["to_rev"], t["type"])
                              for t in report["transitions"]], expected)
            self.assertEqual(report["passing"], selected[-1][2])
            self.assertEqual(report["truncated"], "--max-steps" in extra)
        self.assertEqual(self.db.read_bytes(), before)

    def test_bisect_recomputes_tie_positions_when_earlier_keys_appear(self):
        # The older "b" row acquires a different key position without changing
        # its checksum, term frequency, document length or revision.
        self.atomic(*(dict(op="put", id=f"z/{i:03}", text="word") for i in reversed(range(512))),
                    dict(op="put", id="b", text="word"))
        self.raw("put", "a", "word", "--type", "text")
        self.raw("delete", "a")
        report = self.result("bisect", "--text", "word", "--expect", "b", "--top", "1")
        self.assertEqual([(t["type"], t["from_commit"], t["to_commit"]) for t in report["transitions"]],
                         [("regressed", 1, 2), ("recovered", 2, 3)])
        self.assertEqual(report["rank"], 1)

    def test_bisect_rechecks_vector_links_and_metadata_independently(self):
        self.atomic(dict(op="vector", id="a", vector=[1, 0]),
                    dict(op="vector", id="b", vector=[0, 1]),
                    dict(op="put", id="a", doc={"visible": True}),
                    dict(op="put", id="b", doc={"visible": True}))
        self.raw("put", "a", '{"visible":false}')
        self.raw("put", "a", '{"visible":true}')
        self.raw("vector", "put", "a", "[1]")
        self.raw("vector", "put", "a", "[1,0]")
        self.raw("vector", "delete", "a")
        self.raw("vector", "put", "a", "[1,0]")
        self.raw("vector", "put", "a", "[-1,0]")
        query = ["--text", "absent", "--vector", "[1,0]", "--where", "visible=true"]
        results = [self.result("search", *query, "--commit", str(i), "--limit", "1")["hits"][0]["id"]
                   for i in range(1, 9)]
        self.assertEqual(results, ["a", "b"] * 4)
        report = self.result("bisect", *query, "--expect", "a", "--top", "1")
        self.assertEqual([r["to_commit"] for r in report["transitions"]], list(range(2, 9)))
        self.assertEqual([r["type"] for r in report["transitions"]], ["regressed", "recovered"] * 3 + ["regressed"])
        self.assertEqual(report["culprit_commit"], 8)
        self.assertEqual(report["culprit_changes"]["vectors"]["updated"], ["a"])

    def test_bisect_identifies_merge_before_same_revision_index(self):
        self.raw("put", "a", "hit", "--type", "text")
        self.raw("branch", "create", "test")
        self.raw("put", "a", "miss", "--type", "text", "--branch", "test")
        self.raw("put", "k", "{}")
        self.assertEqual(self.result("merge", "test")["commit"], 5)
        index = self.result("index", "create", "--field", "n")
        self.assertEqual((index["commit"], index["rev"]), (6, 4))
        args = ("bisect", "--text", "hit", "--expect", "a", "--top", "1")
        report = self.result(*args)
        self.assertEqual((report["culprit_commit"], report["culprit_rev"]), (5, 4))
        step, = report["transitions"]
        self.assertEqual((step["from_commit"], step["to_commit"]), (4, 5))
        self.assertIsNone(self.result(*args, "--to", "3")["culprit_commit"])

    def test_eval_equal_mean_recall_does_not_trip_gate(self):
        # Move the first query from rank 2 to ranks 1-3 while removing
        # the second query's hits at ranks 3 and 4. MRR and NDCG improve.
        self.atomic(*(dict(op="put", id=key, text=word) for key, word in
                      [("2", "cat"), ("a", "cat"), ("b", "dog"), ("c", "dog"), ("0", "dog"), ("1", "dog")]))
        self.raw("snapshot", "create", "before")
        self.raw("delete", "2")
        self.atomic(*(dict(op="put", id=key, text="cat") for key in ("b", "c")))
        queries = [dict(id=word, text=word, relevant=list("abcdefghij")) for word in ("cat", "dog")]
        report = self.result("eval", "--compare", "snapshot:before", "branch:main",
                             "--suite-stdin", "--fail-on-regression", data=lines(queries))
        self.assertEqual([(q["from"]["recall"], q["to"]["recall"]) for q in report["queries"]],
                         [(0.1, 0.3), (0.2, 0)])
        self.assertEqual(report["aggregate"]["delta_recall"], 0.15 - (0.1 + 0.2) / 2)
        self.assertGreater(report["aggregate"]["delta_mrr"], 0)
        self.assertGreater(report["aggregate"]["delta_ndcg"], 0)
        self.assertFalse(report["regressed"])
        self.assertTrue(report["queries"][1]["regressed"])

    def test_eval_f32_coordinates_and_validation_bounds(self):
        self.raw("vector", "put", "a", "[1]")
        args = ("eval", "--compare", "branch:main", "branch:main", "--suite-stdin")
        query = b'{"id":"q","text":"tag","relevant":["a"],"vector":'
        large = b"[10000000000000000000]"
        self.assertEqual(self.result("search", "--text", "tag", "--vector", large.decode())["hits"][0]["id"], "a")
        report = self.result(*args, data=query + large + b"}")
        self.assertEqual(report["aggregate"]["to"]["recall"], 1)
        for vector, code in [(b"[" + b"1" * 129 + b"]", "ERR_LIMIT_EXCEEDED"),
                             (b"[" * 64 + b"1" + b"]" * 64, "ERR_LIMIT_EXCEEDED"),
                             (b"[1,1e-99]", "ERR_INVALID_VECTOR"), (b"[1e39]", "ERR_INVALID_VECTOR"),
                             (large + b',"vec\\u0074or":[1]', "ERR_DUPLICATE_KEY")]:
            self.fail_with(code, *args, data=query + vector + b"}")
        self.fail_with("ERR_INVALID_JSON", "put", "doc", '{"vector":[10000000000000000000]}')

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

    def test_batched_eval_term_isolation_dimensions_and_partial_revisions(self):
        self.atomic(dict(op="put", id="a", text="q255 shared"),
                    dict(op="put", id="b", text="q511 shared"),
                    dict(op="vector", id="c", vector=[1, 0]),
                    dict(op="vector", id="d", vector=[1]))
        qs = [dict(id="first", text=" ".join(f"q{i}" for i in range(256)), relevant=["a"]),
              dict(id="second", text=" ".join(f"q{i}" for i in range(256, 512)), relevant=["b"]),
              dict(id="third", text="absent", vector=[1, 0], relevant=["c"]),
              dict(id="fourth", text="absent", vector=[1], relevant=["d"]),
              dict(id="fifth", text="q255 Q255", relevant=["b"])]
        args = ("eval", "--compare", "rev:2", "rev:4", "--suite-stdin", "--k", "1")
        report = self.result(*args, data=lines(qs))
        self.assertEqual([q["from"]["recall"] for q in report["queries"]], [1, 1, 0, 0, 0])
        self.assertEqual([q["to"]["recall"] for q in report["queries"]], [1, 1, 1, 1, 0])
        for q, actual in zip(qs, report["queries"]):
            self.assertEqual(self.result(*args, data=lines([q]))["queries"][0], actual)
        qs[0]["text"] += " q256"
        self.fail_with("ERR_LIMIT_EXCEEDED", *args, data=lines(qs))

    def test_partial_revision_cannot_reuse_a_later_head_as_its_visible_row(self):
        self.atomic(dict(op="put", id="a", doc={"name": "hit", "visible": True}),
                    dict(op="put", id="b", doc={"name": "other", "visible": True}),
                    dict(op="vector", id="a", vector=[1, 0]),
                    dict(op="vector", id="b", vector=[0, 1]),
                    dict(op="put", id="a", doc={"name": "other", "visible": False}),
                    dict(op="vector", id="a", vector=[-1, 0]))
        self.raw("snapshot", "create", "late")
        self.raw("put", "unrelated", "{}")
        q = dict(id="q", text="hit", vector=[1, 0], relevant=["a"], k=1)
        for before, after in (("rev:4", "snapshot:late"), ("rev:4", "branch:main")):
            for a, b, expected in ((before, after, (1, 0)), (after, before, (0, 1))):
                row, = self.result("eval", "--suite-stdin", "--compare", a, b, "--where", "visible=true",
                                   data=lines([q]))["queries"]
                self.assertEqual((row["from"]["recall"], row["to"]["recall"]), expected)
                diff = self.result("search-diff", "--text", "hit", "--vector", "[1,0]", "--where", "visible=true",
                                   "--from", a, "--to", b, "--limit", "1")
                self.assertEqual((diff["summary"]["entered"], diff["summary"]["exited"]), (1, 1))

    def test_eval_reuses_only_identical_complete_embedding_ranges(self):
        self.atomic(dict(op="put", id="p/a", doc={"name": "hit", "visible": True}),
                    dict(op="put", id="p/b", doc={"name": "other", "visible": True}),
                    dict(op="vector", id="p/a", vector=[1, 0]),
                    dict(op="vector", id="p/b", vector=[0, 1]),
                    dict(op="vector", id="p/c", vector=[1]))
        self.raw("snapshot", "create", "base")
        cases = [
            ("put", "p/a", '{"name":"changed","visible":false}'),
            ("vector", "put", "p/a", "[-1,0]"),
            ("vector", "put", "p/c", "[1,0]"),
            ("vector", "put", "p/d", "[0,1]"),
            ("vector", "delete", "p/b"),
        ]
        for change in cases:
            self.raw(*change)
            for scope in ([], ["--where", "visible=true"]):
                # Include one query for each possible hit to reconstruct
                # every individual rank from MRR without comparing means.
                expected, suite = [], []
                for text, vector in (("hit", [1, 0]), ("other", [0, 1]), ("absent", [1])):
                    ranks = []
                    for selector in (["--snapshot", "base"], ["--branch", "main"]):
                        hits = self.result("search", "--text", text, "--vector", json.dumps(vector), "--prefix", "p/",
                                           *scope, *selector)["hits"]
                        ranks.append({h["id"]: i for i, h in enumerate(hits, 1)})
                    for key in ("p/a", "p/b", "p/c", "p/d"):
                        suite.append(dict(id=f"{text}-{key}", text=text, vector=vector, relevant=[key]))
                        expected.append([r.get(key) for r in ranks])
                for sides, targets in ((["snapshot:base", "branch:main"], expected),
                                       (["branch:main", "snapshot:base"], [e[::-1] for e in expected])):
                    report = self.result("eval", "--suite-stdin", "--compare", *sides,
                                         "--prefix", "p/", *scope, data=lines(suite))
                    for row, ranks in zip(report["queries"], targets, strict=True):
                        for side, rank in zip(("from", "to"), ranks, strict=True):
                            self.assertAlmostEqual(row[side]["mrr"], 1 / rank if rank else 0)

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

    def test_merge_filter_literals_and_preview_byte_identity(self):
        self.raw("branch", "create", "test")
        for key in ("--preview", "k"):
            self.raw("put", key, "{}", "--branch", "test")
        before = self.db.read_bytes()
        for mode in ("--exclude", "--only"):
            for flag in ("--preview", "--dry-run", "--branch", "--other"):
                self.fail_with("ERR_INVALID_ARG", "merge", "test", mode, flag)
                self.assertEqual(self.db.read_bytes(), before)
            self.fail_with("ERR_INVALID_ARG", "merge", "test", mode + "=")
            plan = self.result("merge", "test", mode + "=--preview", "--preview")
            self.assertTrue(plan["dry_run"])
            self.assertEqual(plan["changes"], 1)
            self.assertEqual(self.db.read_bytes(), before)
        self.fail_with("ERR_INVALID_ARG", "merge", "test", "--only=k", "--exclude", "k")
        self.assertEqual(self.db.read_bytes(), before)
        self.raw("merge", "test", "--only=--preview")
        self.assertEqual(self.result("get", "--preview")["doc"], {})
        self.fail_with("ERR_NOT_FOUND", "get", "k", rc=3)

    def test_review_continues_after_field_limit(self):
        self.raw("put", "big", "{}")
        self.raw("branch", "create", "work")
        for branch in ("main", "work"):
            data = json.dumps({branch + str(i): 1 for i in range(32769)}).encode()
            self.raw("put", "big", "--stdin", "--branch", branch, data=data)
        self.raw("put", "small", "{}", "--branch", "work")
        before = self.db.read_bytes()
        report = self.result("review", "work")
        self.assertEqual(report["verdict"], "BLOCKED")
        self.assertEqual(report["documents"]["added"], ["small"])
        self.assertEqual(report["documents"]["updated"], ["big"])
        conflict, = report["documents"]["conflicts"]
        self.assertEqual(conflict["id"], "big")
        self.assertFalse(conflict["auto_mergeable"])
        self.assertEqual(conflict["reason"], "field_limit_exceeded")
        self.fail_with("ERR_LIMIT_EXCEEDED", "merge", "work", "--json-fields", "--preview")
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(self.result("merge", "work", "--json-fields", "--only=small")["changes"], 1)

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
            self.assertEqual(db.merge(source, exclude=["--preview"], preview=True)["changes"], 1)
            self.assertEqual(db.merge(source, only=["--dry-run"], preview=True)["changes"], 0)
            db.merge(source, only=["d"], if_head=report["ours"], if_source_head=report["theirs"])
            self.assertEqual(db.get("d"), b"miss")
