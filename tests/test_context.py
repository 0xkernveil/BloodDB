"""Versioned multi-hop context and independent checks of traversal order and bounds."""
import json
import random
import struct

from native import StoreCase


def edge(a, b, relation="link", **props):
    return {"op": "edge", "from": a, "relation": relation, "to": b, "doc": props}


def nodes(result):
    return [(n["id"], n["hop"]) for n in result["nodes"]]


def links(result):
    return [(e["from"], e["relation"], e["to"]) for e in result["edges"]]


class Context(StoreCase):
    def setUp(self):
        super().setUp()
        self.plain = self.db
        self.db = self.dir / "graph.bdb"
        self.raw("init", "--memory")
        self.atomic(dict(op="put", id="p/a", doc={"name": "needle", "group": "red"}),
                    dict(op="put", id="p/b", doc={"name": "neighbor", "group": "red"}),
                    dict(op="put", id="p/c", doc={"name": "third", "group": "blue"}),
                    dict(op="put", id="p/d", text="text\nline 2"),
                    dict(op="put", id="z", base64="AAH/"),
                    dict(op="vector", id="p/a", vector=[1, 0]),
                    dict(op="vector", id="p/b", vector=[0, 1]),
                    dict(op="vector", id="orphan", vector=[-1, 0]),
                    edge("p/a", "p/b", weight=1), edge("p/b", "p/c"), edge("p/c", "p/a"),
                    edge("p/b", "p/b"), edge("p/d", "p/a"), edge("p/a", "z", "other"),
                    edge("p/c", "missing"), edge("orphan", "p/a"))
        self.raw("snapshot", "create", "base")
        self.raw("branch", "create", "draft")

    def get_context(self, *args):
        return self.result("context", "--text", "needle", "--limit", "1", *args)

    def test_graph_cycle_minimum_distances_and_deterministic_order(self):
        before = self.db.read_bytes()
        args = ("--relation", "link", "--hops", "4", "--prefix", "p/")
        result = self.get_context(*args)
        self.assertEqual((result["commit"], result["rev"], result["truncated"]), (1, 16, False))
        self.assertEqual(nodes(result), [("p/a", 0), ("p/b", 1), ("p/c", 2)])
        self.assertEqual(links(result), [("p/a", "link", "p/b"), ("p/b", "link", "p/b"),
                                        ("p/b", "link", "p/c"), ("p/c", "link", "p/a")])
        self.assertEqual(result["edges"][0]["properties"], {"weight": 1})
        self.assertEqual(result["nodes"][1]["doc"], {"name": "neighbor", "group": "red"})
        self.assertEqual(result, self.get_context(*args))
        backwards = self.get_context("--prefix", "p/", "--direction", "in", "--hops", "2")
        self.assertEqual(nodes(backwards), [("p/a", 0), ("p/c", 1), ("p/d", 1), ("p/b", 2)])
        self.assertEqual(backwards["nodes"][2]["text"], "text\nline 2")
        both = self.get_context("--direction", "both", "--hops", "4")
        self.assertEqual(nodes(both), [("p/a", 0), ("p/b", 1), ("z", 1), ("orphan", 1),
                                       ("p/c", 1), ("p/d", 1), ("missing", 2)])
        self.assertEqual(len(set(links(both))), 8)
        self.assertEqual(len(both["edges"]), 8)
        self.assertEqual(both["nodes"][2]["base64"], "AAH/")
        self.assertEqual(both["nodes"][-1], {"id": "missing", "hop": 2, "found": False})
        self.assertEqual(before, self.db.read_bytes())

    def test_all_seed_modes_match_their_corresponding_search(self):
        for query, source in [(("--text", "needle"), ("search", "--text", "needle")),
                              (("--vector", "[1,0]"), ("vector", "search", "[1,0]")),
                              (("--id", "p/b"), ("vector", "search", "--id", "p/b")),
                              (("--text", "needle", "--vector", "[0,1]"),
                               ("search", "--text", "needle", "--vector", "[0,1]")),
                              (("--text", "needle", "--id", "p/b"),
                               ("search", "--text", "needle", "--vector", "[0,1]"))]:
            with self.subTest(query=query):
                args = ("--limit", "2", "--explain", "--snapshot", "base")
                result = self.result("context", *query, *args)
                self.assertEqual(result["seeds"], self.result(*source, *args)["hits"])
                unique = [r["id"] for r in result["nodes"]]
                self.assertEqual(len(unique), len(set(unique)))
                self.assertEqual([x for x, hop in nodes(result) if hop == 0], [s["id"] for s in result["seeds"]])
        self.assertEqual(self.result("context", "--vector", "--f32le", data=struct.pack("<ff", 1, 0)),
                         self.result("context", "--vector", "[1,0]"))

    def test_graph_scope_excludes_unmatched_nodes_and_skips_physical_rows(self):
        self.raw("edge", "add", "p/a", "leak", "@vector/p/a")
        self.raw("edge", "add", "p/a", "leak", "@edge/p%2Fa/link/p%2Fb")
        scoped = self.get_context("--where", "group=red", "--where", "name?", "--hops", "4", "--direction", "both")
        self.assertEqual(nodes(scoped), [("p/a", 0), ("p/b", 1)])
        self.assertEqual(links(scoped), [("p/a", "link", "p/b"), ("p/b", "link", "p/b")])
        self.assertFalse(scoped["truncated"])
        reserved = self.get_context("--relation", "leak")
        self.assertTrue(all(not r["found"] for r in reserved["nodes"][1:]))
        self.assertEqual(self.get_context("--prefix", "other/")["nodes"], [])
        self.assertEqual(self.get_context("--where", "group=blue")["edges"], [])

    def test_ceiling_selects_documents_and_edges_inside_a_batch(self):
        self.assertEqual(nodes(self.get_context("--rev", "8")), [("p/a", 0)])
        self.assertEqual(nodes(self.get_context("--rev", "9")), [("p/a", 0), ("p/b", 1)])
        self.raw("put", "p/b", '{"name":"replacement"}', "--branch", "draft")
        self.raw("edge", "add", "p/a", "link", "p/b", '{"weight":4}', "--branch", "draft")
        self.raw("edge", "remove", "p/a", "link", "p/b")
        self.assertEqual(self.get_context("--relation", "link")["edges"], [])
        for view in (("--snapshot", "base"), ("--commit", "1"), ("--at", "16")):
            result = self.get_context("--relation", "link", *view)
            self.assertEqual(result["nodes"][1]["doc"]["name"], "neighbor")
            self.assertEqual(result["edges"][0]["properties"], {"weight": 1})
        draft = self.get_context("--branch", "draft", "--relation", "link")
        self.assertEqual(draft["rev"], 18)
        self.assertEqual(draft["nodes"][1]["doc"]["name"], "replacement")
        self.assertEqual(draft["edges"][0]["properties"], {"weight": 4})

    def test_bounds_no_dangling_output_or_false_truncation(self):
        for flag, limit in (("--max-nodes", 1), ("--max-nodes", 2), ("--max-edges", 1), ("--max-edges", 2)):
            result = self.get_context("--direction", "both", "--hops", "3", flag, str(limit))
            self.assertTrue(result["truncated"])
            self.assertEqual(len(result["nodes" if flag == "--max-nodes" else "edges"]), limit)
            ids = {x["id"] for x in result["nodes"]}
            for item in result["edges"]:
                self.assertTrue({item["from"], item["to"]} <= ids)
        result = self.result("context", "--vector", "[1,0]", "--limit", "3", "--max-nodes", "1")
        self.assertEqual(len(result["seeds"]), 1)
        self.assertTrue(result["truncated"])
        exact = self.get_context("--relation", "link", "--max-edges", "1", "--max-nodes", "2")
        self.assertFalse(exact["truncated"])
        self.assertEqual(len(exact["edges"]), 1)

    def test_escaped_adjacency_and_retained_properties(self):
        self.raw("put", "x/%", "--type", "text", "target")
        self.raw("edge", "add", "x/%", "rel/%", "p/a", '{\n"v":9007199254740993\n}')
        result = self.get_context("--direction", "in", "--relation", "rel/%")
        self.assertEqual(links(result), [("x/%", "rel/%", "p/a")])
        self.assertEqual(result["edges"][0]["properties"]["v"], 9007199254740993)
        forward = self.result("context", "--text", "target", "--relation", "rel/%")
        self.assertEqual(links(forward), links(result))

    def test_expanded_text_budget_rejects_escapes_without_partial_output(self):
        data = b"\0" * (4 * 1024 * 1024)
        self.raw("put", "p/b", "--type", "text", "--stdin", data=data)
        self.fail_with("ERR_LIMIT_EXCEEDED", "context", "--text", "needle", "--relation", "link")
        # A worst-case expansion estimate alone must not reject short escapes.
        self.raw("put", "p/b", "--type", "text", "--stdin", data=b"\n" * len(data))
        result = self.get_context("--relation", "link")
        self.assertEqual(result["nodes"][1]["text"], "\n" * len(data))

    def test_context_input_contract(self):
        self.call("context", self.plain, "--text", "needle", rc=2, error="ERR_MEMORY_DISABLED")
        empty = self.dir / "empty.bdb"
        self.call("init", empty, "--memory")
        self.call("context", empty, "--id", "missing", rc=3, error="ERR_NOT_FOUND")
        self.fail_with("ERR_INVALID_ARG", "context")
        self.fail_with("ERR_INVALID_ARG", "context", "--id", "p/a", "--vector", "[1,0]")
        self.fail_with("ERR_NOT_FOUND", "context", "--id", "missing", rc=3)
        for args in (("--direction", "sideways"), ("--hops", "0"), ("--max-nodes", "0"), ("--max-edges", "-1"),
                     ("--direction", "in", "--direction", "both"), ("--hops", "1", "--hops", "2"),
                     ("--branch", "main", "--rev", "1"), ("--where", "bad"), ("--unknown", "1")):
            self.fail_with("ERR_INVALID_ARG", "context", "--text", "needle", *args)
        for args in (("--max-nodes", "1025"), ("--max-edges", "4097"), ("--hops", "9")):
            self.fail_with("ERR_LIMIT_EXCEEDED", "context", "--text", "needle", *args)
        self.fail_with("ERR_INVALID_ARG", "search", "--text", "needle", "--hops", "2")


class GraphOracle(StoreCase):
    def test_random_multiseed_expansion_before_and_after_compaction(self):
        self.db = self.dir / "oracle.bdb"
        self.raw("init", "--memory")
        rng = random.Random(54)
        keys = [f"node{i:02}" for i in range(60)]
        triples = sorted({(rng.choice(keys), rng.choice(["a", "b"]), rng.choice(keys)) for _ in range(360)})
        self.atomic(*(dict(op="put", id=k, text="needle" if i < 3 else "other") for i, k in enumerate(keys)),
                    *(edge(a, b, r) for a, r, b in triples))
        packed = self.dir / "packed.bdb"
        self.raw("compact", "--output", packed)
        for direction in ("out", "in", "both"):
            for relation in ("", "b"):
                args = ["--text", "needle", "--hops", "3", "--direction", direction, "--max-edges", "4096"]
                if relation:
                    args.extend(["--relation", relation])
                result = self.result("context", *args)
                queue = [(k, 0) for k in keys[:3]]
                seen = set(keys[:3])
                emitted = set()
                expected = []
                for key, depth in queue:
                    if depth == 3:
                        break
                    for incoming in (False, True):
                        if (incoming and direction == "out") or (not incoming and direction == "in"):
                            continue
                        for triple in triples:
                            source, rel, dest = triple
                            if key != (dest if incoming else source) or (relation and relation != rel) or triple in emitted:
                                continue
                            emitted.add(triple)
                            expected.append(triple)
                            partner = source if incoming else dest
                            if partner not in seen:
                                seen.add(partner)
                                queue.append((partner, depth + 1))
                self.assertEqual(nodes(result), queue)
                self.assertEqual(links(result), expected)
                self.assertFalse(result["truncated"])
                self.assertEqual(json.loads(self.call("context", packed, *args)), result)
