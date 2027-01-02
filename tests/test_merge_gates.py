"""Candidate state, error atomicity and ordering across the native CLI."""
import json
import os
from native import StoreCase


class MergeGates(StoreCase):
    def setUp(self):
        super().setUp()
        self.db = self.dir / "gates.bdb"
        self.raw("init", "--memory")

    def fork(self):
        self.raw("branch", "create", "draft")

    def put(self, key, doc, branch="main"):
        self.raw("put", key, json.dumps(doc), "--branch", branch)

    def edge(self, a, r, b, branch="main"):
        self.raw("edge", "add", a, r, b, "--branch", branch)

    def blocked(self, *args):
        before = self.db.read_bytes()
        review = self.result("review", "draft", *args)
        self.assertFalse(review["ready"])
        self.assertEqual(review["verdict"], "BLOCKED")
        preview = self.result("merge", "draft", "--dry-run", *args)
        error = self.fail_with("ERR_INVARIANT", "merge", "draft", *args, rc=5)
        for key in ("invariant_violations", "ontology_violations"):
            self.assertEqual(review.get(key), preview.get(key))
            self.assertEqual(error.get(key), preview.get(key))
        self.assertEqual(before, self.db.read_bytes())
        return preview

    def test_candidate_retrieval(self):
        self.put("a", {"text": "needle", "v": 1})
        self.fork()
        self.put("a", {"text": "lost", "v": 1}, "draft")
        self.put("a", {"text": "needle", "v": 2})
        self.put("b", {"text": "safe"}, "draft")
        suite = self.dir / "queries.jsonl"
        data = b'{"id":"q","text":"needle","relevant":["a"],"k":1}'
        suite.write_bytes(data)
        flags = ["--json-fields", "--eval-suite", suite]
        result = self.blocked(*flags)
        self.assertEqual(result["verdict"], "BLOCKED")
        self.assertEqual(result["retrieval"]["aggregate"]["delta_mrr"], -1)
        self.assertEqual(result["retrieval"]["query_drops"][0]["id"], "q")
        self.assertTrue(self.result("review", "draft", *flags, "--exclude", "a")["ready"])
        for bad in [b"", b"{}", data + b"\n" + data]:
            self.fail_with("ERR_INVALID_ARG", "merge", "draft", "--eval-suite", "-", data=bad)
        self.result("merge", "draft", *flags, "--only", "b")
        self.assertEqual(self.result("get", "a")["doc"]["text"], "needle")

    def test_inline_eval_suite_with_option_like_path(self):
        self.put("a", {"text": "needle"})
        self.fork()
        self.put("a", {"text": "lost"}, "draft")
        (self.dir / "--dry-run").write_bytes(b'{"id":"q","text":"needle","relevant":["a"]}')
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)
        plan = self.blocked("--eval-suite=--dry-run")
        self.assertEqual(plan["retrieval"]["aggregate"]["delta_mrr"], -1)
        self.fail_with("ERR_INVALID_ARG", "merge", "draft", "--eval-suite", "--dry-run")

    def test_candidate_vector_only_change(self):
        self.raw("vector", "put", "a", "[1,0]")
        self.raw("vector", "put", "b", "[0,1]")
        self.fork()
        self.raw("vector", "put", "a", "[-1,0]", "--branch", "draft")
        data = b'{"id":"q","text":"absent","vector":[1,0],"relevant":["a"],"k":1}'
        gate = self.result("review", "draft", "--eval-suite", "-", data=data)
        self.assertEqual(gate["verdict"], "BLOCKED")
        oracle = self.result("eval", "--suite-stdin", "--compare", "branch:main", "branch:draft", data=data)
        self.assertEqual(gate["retrieval"]["aggregate"], oracle["aggregate"])

    def skew(self, date):
        key = "booking/101"
        def stay(a, b):
            return dict(arrival=date(a), departure=date(b), owner="a:b", tags=["confirmed"])
        self.put(key, stay(10, 20))
        self.fork()
        self.put(key, stay(18, 20))
        self.put(key, stay(10, 15), "draft")
        rule = "booking/:arrival<@departure"
        args = ["--json-fields", "--assert", rule, "--assert", 'owner="a:b"', "--assert", "tags~=confirmed"]
        preview = self.blocked(*args)
        self.assertEqual(preview["conflicts"], [])
        self.assertEqual(preview["invariant_violations"], [dict(id=key, rule=rule, reason="predicate_failed")])
        self.assertTrue(self.result("review", "draft", *args, "--exclude", key)["ready"])
        atomic = ["--json-fields", "--atomic-prefix", "booking/"]
        conflict = self.result("review", "draft", *atomic)["documents"]["conflicts"][0]
        self.assertFalse(conflict["auto_mergeable"])
        self.assertEqual(conflict["reason"], "atomic_prefix")
        self.fail_with("ERR_CONFLICT", "merge", "draft", *atomic, rc=5)
        self.put(key, stay(10, 22), "draft")
        self.assertEqual(self.result("merge", "draft", *args)["invariant_violations"], [])
        self.assertEqual(self.result("get", key)["doc"], stay(18, 22))

    def test_numeric(self):
        self.skew(int)

    def test_iso(self):
        self.skew(lambda day: f"2026-06-{day}")

    def test_scoped_text_tombstone_and_option_operands(self):
        self.put("gone", {})
        self.fork()
        self.raw("delete", "gone", "--branch", "draft")
        self.raw("put", "-foo", "text", "--type", "text", "--branch", "draft")
        self.put("--preview", {}, "draft")
        got = self.blocked("--assert", "-foo:n?", "--assert", "gone:x?", "--only", "-foo")
        self.assertEqual(got["invariant_violations"][0]["reason"], "not_json")
        self.blocked("--only=--preview", "--assert=--preview:x?")
        self.fail_with("ERR_INVALID_ARG", "merge", "draft", "--atomic-prefix", "--dry-run")

    def test_functional_disjoint_and_selection(self):
        self.fork()
        self.edge("acme", "tier", "enterprise")
        self.edge("acme", "tier", "free", "draft")
        self.edge("acme", "approved", "x")
        self.edge("acme", "rejected", "x", "draft")
        args = ["--unique-relation", "tier", "--disjoint-relations", "approved,rejected"]
        got = self.blocked(*args)["ontology_violations"]
        self.assertEqual(got, [{"kind": "disjoint_relations", "from": "acme", "to": "x",
                                "relations": ["approved", "rejected"]},
                               {"kind": "unique_relation", "from": "acme", "relation": "tier",
                                "targets": ["enterprise", "free"]}])
        self.assertEqual(self.result("review", "draft", *args, "--exclude", "acme")["ontology_violations"], [])
        self.assertEqual(self.blocked(*args, "--only", "free")["ontology_violations"], got[1:])

    def test_duplicate_disjoint_pairs_report_once_in_first_order(self):
        self.fork()
        self.edge("acme", "approved", "x")
        self.edge("acme", "rejected", "x", "draft")
        for repeat in ("approved,rejected", "rejected,approved"):
            with self.subTest(repeat=repeat):
                plan = self.blocked("--disjoint-relations", "approved,rejected", "--disjoint-relations", repeat)
                self.assertEqual(plan["ontology_violations"], [
                    {"kind": "disjoint_relations", "from": "acme", "to": "x", "relations": ["approved", "rejected"]}
                ])

    def test_stale_embedding_follows_vector_selection_and_rewrite_history(self):
        self.put("a", {"v": 1})
        self.raw("vector", "put", "a", "[1,0]")
        self.fork()
        self.put("a", {"v": 2}, "draft")
        self.raw("vector", "put", "a", "[0,1]", "--branch", "draft")
        skipped = self.result("review", "draft", "--exclude=@vector/a")
        self.assertEqual(skipped["documents"]["updated"], ["a"])
        self.assertEqual(skipped["vectors"]["updated"], [])
        self.assertEqual(skipped["vectors"]["stale_embeddings"], ["a"])
        self.assertEqual(skipped["verdict"], "REVIEW_REQUIRED")
        selected = self.result("review", "draft", "--only=a")
        self.assertEqual(selected["vectors"]["updated"], ["a"])
        self.assertEqual(selected["vectors"]["stale_embeddings"], [])
        self.assertEqual(selected["verdict"], "CLEAN")
        # A selected rewrite of the original bytes still refreshes the embedding.
        self.raw("vector", "put", "a", "[1,0]", "--branch", "draft")
        self.assertEqual(self.result("review", "draft", "--only=a")["vectors"]["stale_embeddings"], [])
        self.assertEqual(self.result("review", "draft", "--exclude=@vector/a")["vectors"]["stale_embeddings"], ["a"])

    def test_dangling_candidate_overlay_in_both_directions(self):
        for key in ["a", "b"]:
            self.put(key, {})
        self.edge("a", "r", "b")
        self.fork()
        self.raw("delete", "b", "--branch", "draft")
        self.edge("b", "s", "a")
        self.edge("x", "r", "y", "draft")
        self.edge("a", "t", "new", "draft")
        self.put("new", {}, "draft")
        args = ["--no-dangling-edges"]
        got = self.blocked(*args)["ontology_violations"]
        self.assertEqual([x["missing"] for x in got], ["to", "from", "both"])
        self.assertEqual(self.blocked(*args, "--only", "a")["ontology_violations"][0]["to"], "new")
        self.raw("edge", "remove", "a", "r", "b", "--branch", "draft")
        self.assertEqual(len(self.blocked(*args)["ontology_violations"]), 2)

    def test_edge_removal_and_endpoint_creation(self):
        self.edge("a", "tier", "old")
        self.fork()
        self.raw("edge", "remove", "a", "tier", "old", "--branch", "draft")
        self.edge("a", "tier", "new", "draft")
        self.put("new", {}, "draft")
        self.put("a", {})
        self.result("merge", "draft", "--unique-relation", "tier", "--no-dangling-edges")

    def test_overlap_rank_cutoff_neighbors_and_deletions(self):
        self.raw("vector", "put", "deleted", "[1,0]")
        self.fork()
        self.raw("vector", "delete", "deleted", "--branch", "draft")
        self.raw("vector", "put", "agent", "[1,0]", "--branch", "draft")
        self.raw("vector", "put", "other", "[1,0,0]")
        self.raw("vector", "put", "close", "[1,0.1]")
        self.edge("close", "r", "shared")
        self.edge("shared", "s", "agent", "draft")
        args = ["review", "draft", "--overlap-threshold", "0.95"]
        got = self.result(*args)
        self.assertTrue(got["ready"])
        self.assertEqual(got["verdict"], "REVIEW_REQUIRED")
        self.assertFalse(got["overlaps_truncated"])
        self.assertEqual(len(got["semantic_overlaps"]), 1)
        pair = got["semantic_overlaps"][0]
        self.assertEqual(pair["shared_neighbors"], ["shared"])
        self.assertAlmostEqual(pair["cosine"], 0.99503719)
        self.assertEqual(self.result(*args, "--exclude", "agent")["semantic_overlaps"], [])
        keys = [f"n{i:02}" for i in range(65)]
        self.atomic(*(dict(op="vector", id=k, vector=[1, 0]) for k in reversed(keys)))
        got = self.result(*args)
        self.assertTrue(got["overlaps_truncated"])
        self.assertEqual([p["ours_id"] for p in got["semantic_overlaps"]], keys[:64])
        self.assertEqual(self.result(*args), got)

    def test_overlap_queries_include_conflicts_and_equal_target_edits(self):
        self.fork()
        for branch in ("main", "draft"):
            self.raw("vector", "put", "equal", "[1,0]", "--branch", branch)
        self.raw("vector", "put", "clash", "[0,1]")
        self.raw("vector", "put", "clash", "[1,0]", "--branch", "draft")
        self.raw("vector", "put", "peer", "[1,0]")
        got = self.result("review", "draft", "--overlap-threshold", "1")
        self.assertFalse(got["ready"])
        self.assertEqual([(h["theirs_id"], h["ours_id"]) for h in got["semantic_overlaps"]],
                         [("clash", "equal"), ("clash", "peer"), ("equal", "peer")])

    def test_limits_and_invalid_rules(self):
        self.fork()
        for flag, value in [("--assert", "n?"), ("--unique-relation", "x"),
                            ("--disjoint-relations", "x,y"), ("--atomic-prefix", "a")]:
            self.fail_with("ERR_LIMIT_EXCEEDED", "review", "draft", *([flag, value] * 17))
        self.fail_with("ERR_LIMIT_EXCEEDED", "review", "draft", "--assert", "é" * 2048 + "?")
        for value in ("a", "a,a", "a,", ",b", "a,b,c"):
            self.fail_with("ERR_INVALID_ARG", "merge", "draft", "--disjoint-relations", value)
        for value in ("0", "-1", "1.1", "1.00000000000000000001", "100000000000000000001e-20", "nan", "inf", "1x"):
            self.fail_with("ERR_INVALID_ARG", "review", "draft", "--overlap-threshold", value)
        self.fail_with("ERR_INVALID_ARG", "merge", "draft", "--overlap-threshold", "1")
