"""Metadata predicates are applied to a single selected view before ranking."""
from decimal import Decimal
import json
import operator
import random

from native import StoreCase, lines, records


def ids(result):
    return [h["id"] for h in result["hits"]]


class Predicates(StoreCase):
    def test_numeric_comparison_against_decimal(self):
        # Include pairs that collapse to the same binary64, even at i64 limits.
        values = ["-9223372036854775808", "-9007199254740993", "-0.01250001", "-1e-300", "-0", "0e99",
                  "0.001", "0.0010", "5e-324", "9.999e10", "0.1", "0.10000000000000000001",
                  "9007199254740992", "9007199254740993", "9223372036854775807", "1e308"]
        rng = random.Random(23)
        values.extend(f"{rng.randrange(-99999999, 99999999)}.{rng.randrange(10**9):09}e{rng.randrange(-80, 80)}"
                      for _ in range(50))
        data = "".join('{"op":"put","id":"%03d","doc":{"body":"tag","n":%s}}\n' % (i, n)
                       for i, n in enumerate(values))
        self.raw("batch", "--atomic", data=data.encode())
        for op, predicate in (("=", operator.eq), ("!=", operator.ne), ("<", operator.lt), (">", operator.gt),
                              ("<=", operator.le), (">=", operator.ge)):
            for rhs in values[:16:2] + values[-2:]:
                with self.subTest(op=op, rhs=rhs):
                    result = self.result("search", "--text", "tag", "--limit", "100", "--where", f"n{op}{rhs}")
                    expected = [f"{i:03d}" for i, n in enumerate(values) if predicate(Decimal(n), Decimal(rhs))]
                    self.assertEqual(ids(result), expected)

    def test_types_escaping_presence_and_membership(self):
        self.raw("put", "a", '{"body":"hit","m\\u0065ta":{"优先":4,"\u044d\u043a\u0440\u0430\u043d":"A=B"},"tags":["\\u00e9",null,1],"ok":true,"x":null}')
        self.raw("put", "b", '{"body":"hit","meta":[{"优先":4}],"tags":["1",["é"]],"ok":1}')
        self.raw("put", "c", "--type", "text", "hit")
        self.raw("put", "d", "--type", "bytes", "hit")
        cases = {"meta.优先>=4": ["a"], "meta.\u044d\u043a\u0440\u0430\u043d=\"A=B\"": ["a"], "tags~=é": ["a"],
                 "tags~=null": ["a"], "tags~=1": ["a"], 'tags~="1"': ["b"], "ok=true": ["a"],
                 "ok=1": ["b"], "ok!=true": ["b"], "ok?": ["b", "a"], "x?": ["a"], "x=null": ["a"],
                 "x!=null": [], "body=hit": ["b", "a"], "body=Hit": [], 'meta!="x"': []}
        before = self.db.read_bytes()
        for expression, expected in cases.items():
            with self.subTest(expression=expression):
                self.assertEqual(ids(self.result("search", "--text", "hit", "--where", expression)), expected)
        self.assertEqual(self.db.read_bytes(), before)

    def test_json_whitespace_on_typed_literals_and_bare_identifiers(self):
        self.raw("put", "a", '{"body":"hit","x":true,"y":false,"n":null,"tags":["blue"]}')
        self.raw("put", "b", '{"body":"hit","x":"true","y":"false","n":"null","tags":["blue "]}')
        for rule in ("x=true ", "y=false\t", "n=null\r\n", "tags~= blue ", 'tags~= "blue" '):
            with self.subTest(rule=rule):
                self.assertEqual(ids(self.result("search", "--text", "hit", "--where", rule)), ["a"])
        self.fail_with("ERR_INVALID_ARG", "search", "--text", "hit", "--where", "x= \t")

    def test_invalid_where_is_rejected_even_on_empty_data(self):
        args = ["search", "--text", "hit"]
        self.fail_with("ERR_INVALID_ARG", *args, "--where")
        for s in ["", "a", "a..b=1", "a==yes", "a~=false!", "a?1", "a=[]", "a~={}", "a>=null", "a=1e400",
                  "a=-Infinity", "a=NaN", "a=--branch", 'a="broken', "a=\x01"]:
            self.fail_with("ERR_INVALID_ARG", *args, "--where", s)
        for s in ["a." * 16 + "a?", "a=" + "x" * 4095]:
            self.fail_with("ERR_LIMIT_EXCEEDED", *args, "--where", s)
        self.fail_with("ERR_LIMIT_EXCEEDED", *args, *(["--where", "a?"] * 17))


class FilteredListing(StoreCase):
    def test_scan_and_export_match_only_live_json_documents(self):
        self.db = self.dir / "memory.bdb"
        self.raw("init", "--memory")
        self.atomic(*(dict(op="put", id=f"{p}/{i}", doc={"n": i, "team": "red" if i % 2 else "blue"})
                      for p in "ab" for i in range(4)),
                    dict(op="put", id="text", text="red"), dict(op="put", id="bytes", base64="AA=="),
                    dict(op="vector", id="a/1", vector=[1]),
                    {"op": "edge", "from": "a/1", "relation": "r", "to": "a/3", "doc": {"n": 1, "team": "red"}})
        self.raw("snapshot", "create", "base")
        self.raw("delete", "a/1")
        self.raw("put", "b/2", '{"n":2,"team":"red"}')
        red = ("--where", "team=red")
        cases = {(): ["a/3", "b/1", "b/2", "b/3"], ("--prefix", "b/", "--where", "n>=2"): ["b/2", "b/3"],
                 ("--snapshot", "base"): ["a/1", "a/3", "b/1", "b/3"], ("--where", "missing?"): [],
                 ("--prefix", "@edge/"): []}
        before = self.db.read_bytes()
        for args, expected in cases.items():
            with self.subTest(args=args):
                rows = records(self.raw("scan", *red, *args))
                self.assertEqual([row["id"] for row in rows], expected)
                everything = records(self.raw("scan", *(x for x in args if x not in ("--where", "n>=2", "missing?"))))
                self.assertEqual(rows, [row for row in everything if row["id"] in expected])
                self.assertEqual(records(self.raw("export", "--format", "jsonl", *red, *args)), rows)
                keys = records(self.raw("scan", "--keys", *red, *args))
                self.assertEqual([row["id"] for row in keys], expected)
        for args in (("scan", "--where", "a.."), ("get", "a/3", *red), ("history", "a/3", *red),
                     ("export", "--format", "jsonl", "--all-revisions", *red)):
            self.fail_with("ERR_INVALID_ARG", *args)
        self.assertEqual(self.db.read_bytes(), before)

class FilteredMemory(StoreCase):
    filters = ("--prefix", "p/", "--where", "meta.group=red", "--where", "meta.priority>=2", "--where", "tags~=test")
    search = ("--text", "hit", "--vector", "[1,0]")

    def setUp(self):
        super().setUp()
        self.db = self.dir / "memory.bdb"
        self.raw("init", "--memory")
        rows = [dict(op="vector", id="p/orphan", vector=[1, 0]),
                dict(op="vector", id="p/b", vector=[0, 1]),
                dict(op="vector", id="p/a", vector=[-1, 0]),
                dict(op="vector", id="p/no", vector=[1, 0]),
                dict(op="vector", id="p/wrong", vector=[1]),
                dict(op="put", id="p/text", text="hit hit hit"),
                dict(op="put", id="p/no", doc=self.doc("hit hit", 1)),
                dict(op="put", id="p/b", doc=self.doc("miss", 4)),
                dict(op="put", id="p/a", doc=self.doc("hit", 2)),
                dict(op="put", id="p/wrong", doc=self.doc("hit", 2)),
                dict(op="put", id="other", doc=self.doc("hit", 2))]
        self.atomic(*rows)
        self.raw("snapshot", "create", "base")
        self.raw("branch", "create", "exp")
        self.subset = self.dir / "subset.bdb"
        self.call("init", self.subset, "--memory")
        self.call("batch", self.subset, "--atomic", data=lines([r for r in rows if r["id"] in {"p/a", "p/b", "p/wrong"}]))

    @staticmethod
    def doc(text, n):
        return {"body": text, "tags": ["test"], "meta": {"group": "red", "priority": n}}

    def test_pre_ranking_matches_a_physically_filtered_database(self):
        for args in (self.search, ("--text", "hit")):
            full = self.result("search", *args, *self.filters)
            subset = json.loads(self.call("search", self.subset, *args))
            self.assertEqual(full, subset)
        vector = self.result("vector", "search", "[1,0]", *self.filters)
        self.assertEqual(ids(vector), ["p/b", "p/a"])
        self.assertEqual((vector["scanned"], vector["skipped_dimensions"]), (2, 1))
        self.assertIn("p/orphan", ids(self.result("search", *self.search)))
        self.assertEqual(ids(self.result("vector", "search", "--id", "p/orphan", *self.filters)), ids(vector))

    def test_global_vector_filter_preserves_key_order_and_excludes_edge_properties(self):
        # The global path can reuse one index traversal. The scoped path
        # walks two disjoint ranges. Keep both equivalent across a fold.
        rows = []
        for i in reversed(range(265)):
            key = f"p/tie-{i:03}"
            rows.append(dict(op="vector", id=key, vector=[1, 0]))
            rows.append(dict(op="put", id=key, doc=self.doc("hit", 2 if i % 2 == 0 else 0)))
        self.atomic(*rows)
        self.raw("edge", "add", "p/a", "link", "p/orphan", json.dumps(self.doc("hit", 2)))
        self.raw("delete", "p/tie-000")
        self.raw("vector", "delete", "p/tie-002")
        before = self.db.read_bytes()
        for view, expected in (((), ["p/tie-004", "p/tie-006", "p/tie-008"]),
                               (("--snapshot", "base"), ["p/b", "p/a"])):
            query = ("vector", "search", "[1,0]", "--limit", "3", "--explain", *view)
            scoped = self.result(*query, *self.filters)
            global_result = self.result(*query, *self.filters[2:])
            self.assertEqual(global_result, scoped)
            self.assertEqual(ids(global_result), expected)
        self.assertEqual(before, self.db.read_bytes())

    def test_versioned_membership_and_historical_query_vector(self):
        self.raw("delete", "p/a")
        self.raw("vector", "put", "p/orphan", "[-1,0]")
        self.raw("put", "p/b", json.dumps(self.doc("hit", 0)), "--branch", "exp")
        before = self.db.read_bytes()
        for selector in (("--snapshot", "base"), ("--at", "11"), ("--rev", "11"), ("--commit", "1")):
            self.assertEqual(ids(self.result("vector", "search", "--id", "p/orphan", *self.filters, *selector)),
                             ["p/b", "p/a"])
        self.assertEqual(ids(self.result("vector", "search", "[1,0]", *self.filters, "--rev", "8")), ["p/b"])
        self.assertEqual(ids(self.result("vector", "search", "[1,0]", *self.filters, "--branch", "exp")), ["p/a"])
        self.assertEqual(ids(self.result("vector", "search", "[1,0]", *self.filters)), ["p/b"])
        self.assertNotIn("p/a", ids(self.result("search", *self.search, *self.filters)))
        self.assertIn("p/a", ids(self.result("search", *self.search, *self.filters, "--rev", "11")))
        self.fail_with("ERR_INVALID_ARG", "search", *self.search, "--rev", "1", "--at", "1")
        self.fail_with("ERR_INVALID_ARG", "vector", "search", "[1,0]", "--rev", "1", "--branch", "exp")
        self.fail_with("ERR_REV_OUT_OF_RANGE", "vector", "search", "[1,0]", "--rev", "999", rc=3)
        self.assertEqual(self.db.read_bytes(), before)

    def test_multi_vector_eval_before_and_after_document_filter_decisions(self):
        # The snapshot stores every vector first. On the draft, rewrite
        # vectors after the documents and remove one previously eligible ID.
        self.raw("put", "p/b", json.dumps(self.doc("miss", 1)), "--branch", "exp")
        vectors = {"p/no": [1, 0], "p/b": [0, 1], "p/a": [-1, 0], "p/wrong": [1]}
        self.raw("batch", "--atomic", "--branch", "exp", data=lines(
            dict(op="vector", id=key, vector=vec) for key, vec in vectors.items()))
        suite = []
        for i, vector in enumerate(([1, 0], [0, 1], [-1, 0], [1], [1, 0], [1, 0, 0])):
            suite.append(dict(id=str(i), text="absent", vector=vector, relevant=["p/b"], k=1))
        before = self.db.read_bytes()
        result = self.result("eval", "--suite-stdin", "--compare", "snapshot:base", "branch:exp",
                             *self.filters, data=lines(suite))
        for query, row in zip(suite, result["queries"], strict=True):
            for side, selector in (("from", ("--snapshot", "base")), ("to", ("--branch", "exp"))):
                hits = self.result("search", "--text", query["text"], "--vector", json.dumps(query["vector"]),
                                   "--limit", "1", *self.filters, *selector)
                expected = float(ids(hits) == ["p/b"])
                self.assertEqual(row[side], dict(recall=expected, mrr=expected, ndcg=expected))
        self.assertTrue(result["regressed"])
        self.assertEqual(before, self.db.read_bytes())

    def test_analysis_uses_the_same_eligible_documents_in_both_views(self):
        self.raw("put", "p/a", json.dumps(self.doc("hit", 1)), "--branch", "exp")
        self.raw("put", "p/no", json.dumps(self.doc("hit", 1)), "--branch", "exp")
        before = self.db.read_bytes()
        diff = self.result("search-diff", "--from", "snapshot:base", "--to", "branch:exp", *self.search, *self.filters)
        self.assertEqual(diff["summary"]["exited"], 1)
        self.assertEqual([x["id"] for x in diff["results"] if x["to_rank"] is None], ["p/a"])
        for side, branch in (("from", "main"), ("to", "exp")):
            hits = self.result("search", *self.search, *self.filters, "--branch", branch)["hits"]
            for row in diff["results"]:
                if row[side + "_rank"]:
                    hit = hits[row[side + "_rank"] - 1]
                    self.assertEqual((row["id"], row[side + "_score"]), (hit["id"], hit["score"]))
        suite = [dict(id="q1", text="hit", relevant=["p/a"]), dict(id="q2", text="hit", vector=[1, 0], relevant=["p/a"])]
        result = self.result("eval", "--suite-stdin", "--compare", "snapshot:base", "branch:exp",
                             *self.filters, data=lines(suite))
        self.assertTrue(result["regressed"])
        for row in result["queries"]:
            self.assertEqual((row["from"]["recall"], row["to"]["recall"]), (1, 0))
        report = self.result("bisect", *self.search, "--expect", "p/a", "--top", "3", "--branch", "exp", *self.filters)
        self.assertEqual(report["culprit_rev"], 12)
        self.assertFalse(report["passing"])
        self.assertEqual(self.db.read_bytes(), before)
