"""Field provenance follows physical revision links on the selected first parent."""
import json
import random

from native import StoreCase


def fields(result):
    keys = [row["field"] for row in result["fields"]]
    assert keys == sorted(set(keys))
    return {f["field"]: (f["rev"], f["commit"], f["truncated"]) for f in result["fields"]}


class Blame(StoreCase):
    def test_scoped_edits_and_merge_belong_to_their_first_parent(self):
        self.raw("put", "x", '{"a":1,"b":2,"c":3}')
        self.raw("snapshot", "create", "base")
        self.raw("branch", "create", "draft")
        self.raw("put", "x", '{"b":9,"c":3,"a":1}', "--branch", "draft")
        self.raw("put", "x", '{"a":4,"b":2,"c":3}')
        self.raw("merge", "draft", "--json-fields")
        before = self.db.read_bytes()
        old = (1, 1, False)
        result = self.result("blame", "x")
        self.assertEqual((result["id"], result["commit"], result["rev"]), ("x", 6, 4))
        self.assertEqual(fields(result), {"a": (3, 5, False), "b": (4, 6, False), "c": old})
        self.assertEqual(fields(self.result("blame", "x", "--branch", "draft")),
                         {"a": old, "b": (2, 4, False), "c": old})
        for selector in (("--snapshot", "base"), ("--commit", "1"), ("--rev", "2"),
                         ("--branch", "draft", "--rev", "1")):
            self.assertEqual(fields(self.result("blame", "x", *selector)), dict.fromkeys("abc", old))
        self.assertEqual(before, self.db.read_bytes())

    def test_repeated_key_in_batch_and_partial_revision(self):
        self.atomic(dict(op="put", id="x", doc={"a": 0, "b": 1}),
                    dict(op="put", id="x", doc={"a": 1, "b": 1}),
                    dict(op="put", id="y", doc={}),
                    dict(op="put", id="x", doc={"a": 1, "b": 2}))
        self.assertEqual(fields(self.result("blame", "x")), {"a": (2, 1, False), "b": (4, 1, False)})
        result = self.result("blame", "x", "--rev", "3")
        self.assertEqual(result["rev"], 2)
        self.assertEqual(fields(result), {"a": (2, 1, False), "b": (1, 1, False)})
        self.assertEqual(fields(self.result("blame", "y")), {})

    def test_exact_value_spelling_escaped_keys_null_and_reintroduction(self):
        self.raw("put", "x", r'{"a":1, "b":null,"c":{"x":1},"d":"s","":4,"e":[1]}')
        self.raw("put", "x", r'{"d":"\u0073","c":{"x": 1},"\u0061":1.0,"":4,"e":[1]}')
        self.raw("put", "x", r'{"a":1.0,"b":null,"c":{"x": 1},"d":"\u0073","":4,"e":[1]}')
        self.assertEqual(fields(self.result("blame", "x")), {
            "": (1, 1, False), "a": (2, 2, False), "b": (3, 3, False), "c": (2, 2, False),
            "d": (2, 2, False), "e": (1, 1, False)})
        self.raw("delete", "x")
        self.fail_with("ERR_NOT_FOUND", "blame", "x", rc=3)
        self.raw("restore", "x", "--rev", "3")
        self.assertEqual(set(fields(self.result("blame", "x")).values()), {(5, 5, False)})
        self.raw("put", "x", "--type", "text", "same")
        self.fail_with("ERR_INVALID_ARG", "blame", "x")
        self.raw("put", "x", '{"a":1.0}')
        self.assertEqual(fields(self.result("blame", "x")), {"a": (7, 7, False)})

    def test_retention_reports_unknown_commit_and_history_boundary(self):
        self.raw("put", "x", '{"a":1,"b":1}')
        self.raw("put", "x", '{"a":1,"b":2}')
        self.raw("put", "y", "{}")
        self.raw("put", "x", '{"a":1,"b":3}')
        packed = self.dir / "retained.bdb"
        self.raw("compact", "--output", packed, "--keep-last", "2")
        self.db = packed
        self.fail_with("ERR_HISTORY_PRUNED", "blame", "x", "--rev", "2", rc=3)
        self.assertEqual(fields(self.result("blame", "x")), {"a": (2, None, True), "b": (4, None, False)})
        self.raw("put", "x", '{"a":1,"b":4}')
        head = self.result("status")["commit"]
        self.assertEqual(fields(self.result("blame", "x")), {"a": (2, None, True), "b": (5, head, False)})

    def test_randomized_history_against_last_change_oracle(self):
        rng = random.Random(9847)
        active = {}
        origins = {}
        expected = {}
        rev = 0
        for commit in range(1, 16):
            rows = []
            for _ in range(rng.randrange(1, 6)):
                rev += 1
                name = rng.choice(["a", "z", "\u0451\u0436", "ß", "0"])
                value = rng.choice([None, 0, 3, "abc", {"n": 2}])
                if name in active and rng.random() < 0.2:
                    del active[name], origins[name]
                elif name not in active or active[name] != value:
                    active[name] = value
                    origins[name] = (rev, commit, False)
                rows.append(dict(op="put", id="x", doc=active.copy()))
                expected[rev] = origins.copy()
            self.atomic(*rows)
        for n, result in expected.items():
            self.assertEqual(fields(self.result("blame", "x", "--rev", str(n))), result)
        packed = self.dir / "full.bdb"
        self.raw("compact", "--output", packed)
        # Compaction groups these 15 small edits into one new publication.
        self.assertEqual(json.loads(self.call("status", packed))["commit"], 1)
        self.assertEqual(fields(json.loads(self.call("blame", packed, "x"))),
                         {k: (v[0], 1, False) for k, v in expected[rev].items()})

    def test_rejects_non_json_unknown_flags_and_bad_views(self):
        self.raw("put", "x", "--type", "bytes", "x")
        self.fail_with("ERR_INVALID_ARG", "blame", "x")
        self.fail_with("ERR_NOT_FOUND", "blame", "unknown", rc=3)
        self.fail_with("ERR_REV_OUT_OF_RANGE", "blame", "x", "--rev", "99", rc=3)
        for args in ([], ["x", "--raw"], ["x", "--prefix", "x"], ["x", "--rev", "0"],
                     ["x", "--commit", "1", "--snapshot", "bad"]):
            self.fail_with("ERR_INVALID_ARG", "blame", *args)
