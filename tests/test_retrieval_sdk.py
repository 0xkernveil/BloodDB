"""The high-level native adapters must preserve the CLI result at each view."""
import json
import os
import struct
import sys
import unittest

from native import ROOT, StoreCase, lines

sys.path.insert(0, str(ROOT / "bindings/python"))
from blooddb import BloodDBError, Database, ResponseTooLarge, Session

LIB = ROOT / ("build/libblooddb.dylib" if sys.platform == "darwin" else "build/libblooddb.so")


@unittest.skipUnless(LIB.is_file(), "make bindings first")
class LegacySessionRestore(StoreCase):
    def setUp(self):
        super().setUp()
        self.db = self.dir / "legacy.bdb"
        copy = self.dir / "recovered.bdb"
        self.raw("init", "--format", "v0")
        self.raw("recover", "--output", copy)
        self.raw("put", "old", '{"n":1}')
        self.call("put", copy, "new", '{"n":2}')
        self.assertEqual(self.db.read_bytes()[:64], copy.read_bytes()[:64])
        before = self.db.stat()
        self.session = Session(self.db)
        self.addCleanup(self.session.close)
        self.assertEqual(self.session.result("get", "old")["doc"], {"n": 1})

        # Replace the contents without changing inode, length, UUID or mtime.
        self.db.write_bytes(copy.read_bytes())
        os.utime(self.db, ns=(before.st_atime_ns, before.st_mtime_ns))
        after = self.db.stat()
        self.assertEqual((after.st_ino, after.st_size), (before.st_ino, before.st_size))

    def test_read_restored_key(self):
        self.assertEqual(self.session.result("get", "new")["doc"], {"n": 2})

    def test_write_links_to_restored_head(self):
        # No intervening read through the session before the write.
        self.assertEqual(self.session.result("put", "new", '{"n":3}')["rev"], 2)
        self.assertTrue(self.result("verify")["ok"])
        self.assertEqual(self.result("get", "new")["doc"], {"n": 3})


@unittest.skipUnless(LIB.is_file(), "make bindings first")
class RetrievalSDK(StoreCase):
    def setUp(self):
        super().setUp()
        self.db = self.dir / "native.bdb"
        self.raw("init", "--memory")
        self.atomic(dict(op="put", id="a", doc={"name": "hit", "n": 2}),
                    dict(op="put", id="b", doc={"name": "other", "n": 3}),
                    dict(op="vector", id="a", vector=[1, 0]),
                    dict(op="vector", id="b", vector=[0, 1]),
                    {"op": "edge", "from": "a", "relation": "link", "to": "b"})
        self.raw("snapshot", "create", "base")
        self.raw("put", "a", '{"name":"hit","n":0}')
        self.reader = Session(self.db)
        self.addCleanup(self.reader.close)
        self.adapters = [Database(self.db), self.reader]

    def test_large_vector_gate_fits_compact_suite_limit(self):
        vector = [1] * 16384
        db = self.adapters[0]
        db.put_vector("a", vector)
        db.put_vector("b", [1, -1] * 8192)
        self.raw("branch", "create", "draft")
        db.put_vector("a", [-1] * 16384, "--branch", "draft")
        suite = [dict(id=str(i), text="absent", vector=vector, relevant=["a"], k=1) for i in range(31)]
        compact = "\n".join(json.dumps(q, separators=(",", ":")) for q in suite).encode()
        self.assertLess(len(compact), 1 << 20)
        self.assertGreater(len(lines(suite)), 1 << 20)
        for client in self.adapters:
            with self.subTest(adapter=type(client).__name__):
                report = client.review("draft", eval_suite=suite)
                self.assertEqual(report["verdict"], "BLOCKED")
                self.assertEqual(report["retrieval"]["aggregate"]["delta_mrr"], -1)
                result = client.eval(suite, compare=("branch:main", "branch:draft"))
                self.assertEqual(result["aggregate"], report["retrieval"]["aggregate"])

    def test_merge_requires_explicit_types_before_selecting_or_writing(self):
        for name in ("23", "False"):
            self.raw("branch", "create", name)
        self.raw("put", "change", "{}", "--branch", "23")
        before = self.db.read_bytes()
        for db in self.adapters:
            for call in (lambda: db.review(23), lambda: db.review("23", into=False),
                         lambda: db.merge(23), lambda: db.merge("23", branch=False),
                         lambda: db.merge("23", preview=None), lambda: db.merge("23", preview="false")):
                with self.subTest(adapter=type(db).__name__), self.assertRaises(TypeError):
                    call()
                self.assertEqual(self.db.read_bytes(), before)
            self.assertEqual(db.merge("23", branch="False", preview=True)["changes"], 1)
        self.assertEqual(self.db.read_bytes(), before)

    def test_large_rejected_input_does_not_bleed_into_next_frame(self):
        data = bytes(range(256)) * 8192 + b"tail"
        with self.assertRaises(BloodDBError) as caught:
            self.reader.put("payload", data, "--if-head", 0)
        self.assertEqual(caught.exception.code, "ERR_HEAD_CHANGED")
        self.reader.put("payload", data[::-1])
        self.assertEqual(Database(self.db).get("payload"), data[::-1])

    def test_gate_refusal_drops_selected_view_before_next_session_write(self):
        for name in ("target", "source"):
            self.raw("branch", "create", name)
        self.raw("put", "book", '{"n":4,"limit":3}', "--branch", "source")
        self.raw("vector", "put", "book", "[1,0]", "--branch", "source")
        opts = dict(assertions="book:n<=@limit", unique_relations=["--preview"],
                    no_dangling_edges=True, atomic_prefixes="-foo", disjoint_relations="yes,no")
        before = self.db.read_bytes()
        for db in self.adapters:
            report = db.review("source", into="target", overlap_threshold=1, **opts)
            self.assertEqual(report["semantic_overlaps"][0]["ours_id"], "a")
            self.assertTrue(db.review("source", exclude=["book"], **opts)["ready"])
            self.assertEqual(db.merge("source", branch="target", preview=True, **opts)["invariant_violations"],
                             report["invariant_violations"])
            for invalid in [True, float("inf"), 0]:
                with self.assertRaises(ValueError):
                    db.review("source", overlap_threshold=invalid)
            with self.assertRaises(ValueError):
                db.review("source", assertions="n?\0")
            with self.assertRaises(BloodDBError) as caught:
                db.merge("source", branch="target", **opts)
            self.assertEqual(caught.exception.code, "ERR_INVARIANT")
            self.assertEqual(before, self.db.read_bytes())
        self.reader.result("put", "marker", "{}")
        self.assertEqual(self.result("get", "marker", "--branch", "main")["doc"], {})
        self.fail_with("ERR_NOT_FOUND", "get", "marker", "--branch", "target", rc=3)
        self.assertTrue(self.result("verify")["ok"])

    def test_native_search_and_context_parity(self):
        before = self.db.read_bytes()
        where = ["n>=2", "n<4"]
        args = ["--where", "n>=2", "--where", "n<4", "--limit", "1", "--snapshot", "base", "--explain"]
        for db in self.adapters:
            opts = dict(where=where, limit=1, snapshot="base", explain=True)
            self.assertEqual(db.search(text="hit", **opts), self.result("search", "--text", "hit", *args))
            self.assertEqual(db.search("a", **opts), self.result("vector", "search", "--id", "a", *args))
            self.assertEqual(db.search([1, 0], rev=5, where="n>1"),
                             self.result("vector", "search", "[1,0]", "--rev", "5", "--where", "n>1"))
            expected = self.result("context", "--text", "hit", "--id", "a", "--hops", "2", "--relation", "link",
                                   "--direction", "both", *args)
            self.assertEqual(db.context(text="hit", vector_id="a", relation="link", direction="both", hops=2, **opts),
                             expected)
            self.assertEqual(db.context(text="hit", vector=struct.pack("<ff", 1, 0), direction="both", hops=2, **opts),
                             expected)
            self.assertEqual(db.context(vector=[1, 0], **opts)["seeds"], db.search([1, 0], **opts)["hits"])
            self.assertEqual(db.search(text="hit", where=where)["hits"], [])
        self.assertEqual(self.db.read_bytes(), before)

    def test_field_origins_match_the_selected_cli_view(self):
        for db in self.adapters:
            self.assertEqual(db.blame("a", snapshot="base", rev=3),
                             self.result("blame", "a", "--snapshot", "base", "--rev", "3"))
            self.assertEqual(db.blame("a"), self.result("blame", "a"))
            self.assertEqual([x["rev"] for x in db.blame("a")["fields"]], [6, 1])

    def test_filters_reach_all_analysis_calls(self):
        selectors = ("snapshot:base", "branch:main")
        where = ["n>=2", "name?"]
        args = ["--where", where[0], "--where", where[1]]
        suite = [dict(id="baseline", text="hit", relevant=["a"])]
        for db in self.adapters:
            self.assertEqual(db.search_diff(*selectors, text="hit", where=where),
                             self.result("search-diff", "--text", "hit", "--from", selectors[0],
                                         "--to", selectors[1], *args))
            self.assertEqual(db.bisect(text="hit", top=1, expect="a", where=where),
                             self.result("bisect", "--text", "hit", "--expect", "a", "--top", "1", *args))
            self.assertEqual(db.eval(suite, compare=selectors, where=where),
                             self.result("eval", "--suite-stdin", "--compare", *selectors, *args, data=lines(suite)))

    def test_small_response_and_failures_leave_the_next_view_clean(self):
        db = self.reader
        with self.assertRaises(ResponseTooLarge):
            db.context(text="hit", snapshot="base", capacity=8)
        with self.assertRaises(BloodDBError):
            db.context(text="hit", snapshot="base", where="n==2")
        self.assertEqual(db.context(text="hit")["nodes"][0]["doc"]["n"], 0)
        for kwargs in ({"where": []}, {"where": ["n?"] * 17}, {"where": [42]}, {"where": "n?\x00"},
                       {"snapshot": "base", "rev": 5}, {"explain": 1}, {"hops": True}, {"max_edges": 0},
                       {"direction": "bad"}, {"vector": [1], "vector_id": "a"}):
            with self.assertRaises((ValueError, TypeError)):
                db.context(text="hit", **kwargs)
        db.put("sentinel", "AFTER")
        self.assertEqual(Database(self.db).get("sentinel"), b"AFTER")

    def test_reject_implicit_scope_and_query_coercions(self):
        suite = [dict(id="q", text="hit", relevant=["a"])]
        views = ["snapshot:base", "branch:main"]
        original = self.db.read_bytes()
        for db in self.adapters:
            for call in (lambda: db.search(text="hit", prefix=None),
                         lambda: db.search(text="hit", branch=1),
                         lambda: db.context(text="hit", prefix=None),
                         lambda: db.context(text="hit", snapshot=False),
                         lambda: db.context(vector={1, 0}),
                         lambda: db.search({1: "not", 0: "components"}),
                         lambda: db.search_diff(1, views[1], text="hit"),
                         lambda: db.bisect(text="hit", expect=None, top=1),
                         lambda: db.eval(suite, compare=views, prefix=None),
                         lambda: db.eval(suite, compare=views, fail_on_regression="false"),
                         lambda: db.blame(None)):
                with self.assertRaises(TypeError):
                    call()
            self.assertEqual(db.context(vector=iter([1, 0]))["seeds"], db.search([1, 0])["hits"])
        self.assertEqual(self.db.read_bytes(), original)

    def test_comparison_revision_always_uses_the_active_branch(self):
        db = self.reader
        db.execute("branch", "create", "worker", "--snapshot", "base")
        db.put("a", {"name": "hit", "n": 9}, "--branch", "worker")
        db.batch([dict(op="put", id="a", doc={"name": "hit", "n": 8}),
                  dict(op="put", id="a", doc={"name": "other", "n": 0})])
        head = db.result("status")
        main = head["commit"]
        previous = head["head_rev"] - 1
        worker = db.search(text="hit", branch="worker")["commit"]
        suite = [dict(id="q", text="hit", relevant=["a"])]
        before = self.db.read_bytes()
        for client in self.adapters:
            for left, right, commits, recall in (
                    ("branch:worker", f"rev:{previous}", (worker, main), (0, 1)),
                    (f"rev:{previous}", "branch:worker", (main, worker), (1, 0)),
                    ("branch:worker", "branch:worker", (worker, worker), (0, 0)),
                    (f"rev:{previous}", "branch:main", (main, main), (1, 0))):
                result = client.eval(suite, compare=(left, right), where="n=8")
                diff = client.search_diff(left, right, text="hit", where="n=8")
                for reply in (result, diff):
                    self.assertEqual((reply["from"]["commit"], reply["to"]["commit"]), commits)
                self.assertEqual(tuple(result["queries"][0][k]["recall"] for k in ("from", "to")), recall)
                self.assertEqual(diff["summary"]["entered"], int(recall == (0, 1)))
                self.assertEqual(diff["summary"]["exited"], int(recall == (1, 0)))
                self.assertEqual(client.result("status"), head)
        self.assertEqual(self.db.read_bytes(), before)

    def test_scoped_reads_cannot_redirect_a_subsequent_unscoped_write(self):
        db = self.reader
        db.execute("branch", "create", "agent", "--snapshot", "base")
        db.put("a", {"name": "hit", "n": 9}, "--branch", "agent")
        head = db.result("status")
        self.assertEqual(head["branch"], "main")
        views = ["branch:main", "branch:agent"]
        suite = [{"id": "test", "text": "hit", "vector": [1, 0], "relevant": ["a"]}]
        self.assertEqual(db.context(text="hit", branch="agent", where="n=9")["nodes"][0]["doc"]["n"], 9)
        db.blame("a", branch="agent")
        db.eval(suite, compare=views, where="n>=2")
        db.search_diff(*views, text="hit", where="n>=2")
        db.bisect(text="hit", branch="agent", expect="a", top=1, where="n>=2")
        db.review("main", into="agent")
        self.assertEqual(db.result("status"), head)
        db.put("a", {"name": "main", "n": 10})
        independent = Database(self.db)
        self.assertEqual(independent.result("get", "a")["doc"]["n"], 10)
        self.assertEqual(independent.result("get", "a", "--branch", "agent")["doc"]["n"], 9)
        self.assertEqual(independent.result("get", "a", "--snapshot", "base")["doc"]["n"], 2)
