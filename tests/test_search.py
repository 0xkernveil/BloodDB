"""Independent BM25 and RRF oracle, with native and embedded parity checks."""
from collections import Counter
from fractions import Fraction
import json
import math
import os
import re
import shutil
import subprocess
import sys
import unittest

from native import ROOT, StoreCase


def tokens(value):
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [word for item in value for word in tokens(item)]
    if not isinstance(value, str):
        return []
    return [s.decode() for s in re.findall(rb'[a-z0-9_\x80-\xff]+', value.encode().lower())]


def reference(docs, vectors, text, query=None, prefix=""):
    counts = {k: Counter(tokens(v)) for k, v in docs.items() if k.startswith(prefix)}
    n = len(counts)
    avg = sum(sum(c.values()) for c in counts.values()) / n if n else 0
    parts, cos = {}, {}
    for term in dict.fromkeys(tokens(text)):
        df = sum(term in c for c in counts.values())
        for key, c in counts.items():
            if term in c:
                norm = 1.2 * (0.25 + 0.75 * sum(c.values()) / avg)
                part = math.log((n + 1) / (df + .5)) * 2.2 * c[term] / (c[term] + norm)
                parts.setdefault(key, []).append(part)
    bm = {key: math.fsum(values) for key, values in parts.items()}
    if query:
        for key, v in vectors.items():
            if key.startswith(prefix) and len(v) == len(query):
                cos[key] = sum(a*b for a, b in zip(v, query)) / (math.hypot(*v) * math.hypot(*query))

    def ranks(scores):
        return {k: i for i, k in enumerate(sorted(scores, key=lambda k: (-scores[k], k)), 1)}

    tr, vr = ranks(bm), ranks(cos)
    hits = []
    for key in bm.keys() | cos.keys():
        score = sum(Fraction(1, 60 + r[key]) for r in (tr, vr) if key in r) if query else bm[key]
        hits.append(dict(id=key, score=score, text_score=bm.get(key), vector_score=cos.get(key),
                         text_rank=tr.get(key), vector_rank=vr.get(key)))
    hits.sort(key=lambda h: (-h['score'], h['id']))
    for hit in hits:
        hit["score"] = float(hit["score"])
    return hits


class Search(StoreCase):
    def test_hardlinked_writes_fail_before_mutation(self):
        self.raw("put", "x", '{"v":1}')
        before = self.db.read_bytes()
        alias = self.dir / "alias.bdb"
        os.link(self.db, alias)
        self.fail_with("ERR_IO", "put", "x", '{"v":2}', rc=1)
        self.call("delete", alias, "x", rc=1, error="ERR_IO")
        self.fail_with("ERR_IO", "repair", rc=1)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(alias.read_bytes(), before)
        self.assertTrue(self.result("verify")["ok"])
        alias.unlink()
        self.assertEqual(self.result("put", "x", "{}")["rev"], 2)

    def test_equal_term_contributions_survive_query_permutations(self):
        docs = {"a": "alpha w x y z", "b": "beta w x y z", "c": "other w x y z"}
        self.atomic(*(dict(op="put", id=k, text=v) for k, v in docs.items()))
        query = "alpha w x y z beta"
        first = self.result("search", "--text", query)["hits"]
        second = self.result("search", "--text", "beta z y x w alpha")["hits"]
        self.assertEqual(first, second)
        self.assertEqual([hit["id"] for hit in first], ["a", "b", "c"])
        self.assertEqual(first[0]["score"], first[1]["score"])
        self.assertAlmostEqual(first[0]["score"], reference(docs, {}, query)[0]["score"])

    def test_byte_filters_keep_token_lengths_escapes_and_mask_collisions(self):
        # The 1-, 65- and 129-byte words share one length-mask bit.
        long_token = "e" * 129
        words = ["étoile", "\u0451\u0436", long_token, "z", "z" * 65, "a" * 129, "x" * 40]
        doc = {"ignored": ["ÉTOILE", {"key": "\u0401\u0416"}, long_token.upper(), *words[3:]]}
        self.raw("put", "a", json.dumps(doc, ensure_ascii=True))
        self.raw("put", "b", " ".join(words), "--type", "text")
        self.raw("put", "c", '{"x":"z"}')
        docs = {"a": " ".join(words), "b": " ".join(words), "c": "z"}
        for q in ["étoile \u0451\u0436", "e", long_token, "z", "z" * 65, "z " + long_token]:
            hits = self.result("search", "--text", q)["hits"]
            expected = reference(docs, {}, q)
            self.assertEqual([x["id"] for x in hits], [x["id"] for x in expected])
            for hit, ref in zip(hits, expected):
                self.assertAlmostEqual(hit["score"], ref["score"], places=14)

    def test_packed_rows_and_ties_in_utf8_key_order(self):
        keys = [f"note/{i}" for i in range(1200)] + ["note/é", "note/λ"]
        self.atomic(*(dict(op="put", id=k, text="word") for k in reversed(keys)))
        args = ["--text", "WORD", "--limit", "1024"]
        before = self.result("search", *args)["hits"]
        self.assertEqual([x["id"] for x in before], sorted(keys)[:1024])
        packed = self.dir / "packed.bdb"
        self.raw("compact", "--output", packed)
        self.assertEqual(json.loads(self.call("search", packed, *args))["hits"], before)

    def test_dense_lexical_cutoff_matches_full_sort_at_both_sides_of_heap_threshold(self):
        docs = {f"x/{i:03}": "word " * (1 + (i % 7)) + "end " * (i % 5) for i in range(512)}
        self.atomic(*(dict(op="put", id=k, text=docs[k]) for k in reversed(docs)))
        args = ["--text", "word", "--prefix", "x/", "--limit"]
        full = self.result("search", *args, "512")["hits"]
        self.assertEqual([x["id"] for x in full], [x["id"] for x in reference(docs, {}, "word")])
        for k in (1, 10, 63, 64, 65, 256):
            self.assertEqual(self.result("search", *args, str(k))["hits"], full[:k])

    def test_plain_file_and_validation(self):
        self.raw("put", "a", r'{"ignored":["Bl\u006fodDB_EXEC",{"n":123}]}')
        self.assertEqual(self.result("search", "--text", "blooddb_exec")["hits"][0]["id"], "a")
        for text in ("ignored", "123", "exec", "blood"):
            self.assertEqual(self.result("search", "--text", text)["hits"], [])
        self.fail_with("ERR_MEMORY_DISABLED", "search", "--text", "x", "--vector", "[1]")
        for args in [[], ["--text", "!!!"], ["--text", "a", "--text", "b"],
                     ["--text", "a", "--at", "1", "--branch", "main"], ["--text", "x", "--limit", "0"]]:
            self.fail_with("ERR_INVALID_ARG", "search", *args)
        self.fail_with("ERR_LIMIT_EXCEEDED", "search", "--text", "a", "--limit", "1025")
        self.fail_with("ERR_LIMIT_EXCEEDED", "search", "--text", " ".join(map(str, range(257))))
        self.fail_with("ERR_REV_OUT_OF_RANGE", "search", "--text", "a", "--at", "2", rc=3)


class Hybrid(StoreCase):
    text = "ERR_CORRUPT cve-2026-1234 Example🌍 err_corrupt"
    vector = [1, 0, 0, 0]
    docs = {"p/z": "err_corrupt", "p/a": "ERR_CORRUPT", "p/b": {"ignored": ["CVE-2026-1234", {"x": "Example🌍"}]},
            "p/c": "one two three", "p/d": {}, "other": "Example🌍 Example🌍"}
    vectors = {"p/a": [-1, 0, 0, 0], "p/b": [3, 4, 0, 0], "p/c": [1, 0, 0, 0],
               "p/z": [1], "p/only": [0, 1, 0, 0], "other": [1, 0, 0, 0]}

    def setUp(self):
        super().setUp()
        self.db = self.dir / "memory.bdb"
        self.call("init", self.db, "--memory")
        edits = [dict(op="put", id=k, **({"text": v} if isinstance(v, str) else {"doc": v}))
                 for k, v in self.docs.items()]
        edits += [dict(op="vector", id=k, vector=v) for k, v in self.vectors.items()]
        self.atomic(*edits)
        self.raw("edge", "add", "x", "link", "y", '{"title":"ERR_CORRUPT"}')
        self.raw("put", "bytes", "--type", "bytes", "ERR_CORRUPT")
        self.raw("snapshot", "create", "base")
        self.raw("branch", "create", "draft")

    def compare(self, hits, expected):
        self.assertEqual(len(hits), len(expected))
        for actual, ref in zip(hits, expected):
            self.assertEqual(actual.keys(), ref.keys())
            for key, value in ref.items():
                if isinstance(value, float):
                    self.assertAlmostEqual(actual[key], value, places=14)
                else:
                    self.assertEqual(actual[key], value)

    def test_shared_id_join_matches_unpruned_rational_fusion_and_per_query_ranks(self):
        # Independent text/vector membership, ties, dimension misses, and
        # differently ordered writes. A match for one term must not leak
        # into another query using the same vector channel.
        docs = {f"x/{i:03}": "hit " * (i % 5) + "other " * (5 - i % 5)
                for i in reversed(range(193)) if i % 7}
        vectors = {f"x/{i:03}": ([1, 0], [0, 1], [-1, 0], [1])[i % 4]
                   for i in range(231) if i % 11}
        self.atomic(*(dict(op="vector", id=key, vector=v) for key, v in vectors.items()),
                    *(dict(op="put", id=key, text=v) for key, v in docs.items()))
        query = [1, 0]
        suite = []
        for term in ("hit", "other", "absent"):
            expected = reference(docs, vectors, term, query)
            for k in (1, 7, 37, 256):
                hits = self.result("search", "--text", term, "--vector", "[1,0]", "--prefix", "x/",
                                   "--limit", str(k))["hits"]
                self.compare(hits, expected[:k])
                suite.append(dict(id=f"{term}-{k}", text=term, vector=query, k=k,
                                  relevant=[expected[min(k, len(expected)) - 1]["id"]]))
        data = "\n".join(map(json.dumps, suite)).encode()
        report = self.result("eval", "--suite-stdin", "--compare", "snapshot:base", "branch:main",
                             "--prefix", "x/", data=data)
        for actual, q in zip(report["queries"], suite, strict=True):
            rank = min(q["k"], len(reference(docs, vectors, q["text"], query)))
            self.assertEqual(actual["from"]["recall"], 0)
            self.assertEqual(actual["to"]["recall"], 1)
            self.assertAlmostEqual(actual["to"]["mrr"], 1 / rank)
            self.assertAlmostEqual(actual["to"]["ndcg"], 1 / math.log2(rank + 1))

    def test_two_deep_ranks_can_tie_or_beat_the_leading_single_channel_hit(self):
        # 2 / (60 + 62) == 1 / (60 + 1). The tie goes to "a".
        for position in (61, 62, 63):
            with self.subTest(position=position):
                self.db = self.dir / f"deep-{position}.bdb"
                self.call("init", self.db, "--memory")
                docs = {f"text-{i:04d}": "word word" for i in range(position - 1)}
                docs["a"] = "word"
                vectors = {f"vector-{i:04d}": [1, 0] for i in range(position - 1)}
                vectors["a"] = [0, 1]
                self.atomic(*(dict(op="put", id=k, text=v) for k, v in docs.items()),
                            *(dict(op="vector", id=k, vector=v) for k, v in vectors.items()))
                expected = reference(docs, vectors, "word", [1, 0])
                self.assertEqual(expected[0]["id"], "a" if position <= 62 else "text-0000")
                for limit in (1, 2, 8, 64, 256):
                    hits = self.result("search", "--text", "word", "--vector", "[1,0]",
                                       "--limit", str(limit))["hits"]
                    self.compare(hits, expected[:limit])

    def test_exact_rrf_cutoff(self):
        self.db = self.dir / "cutoff.bdb"
        self.call("init", self.db, "--memory")
        keys = [f"doc{i}" for i in range(1, 40)]
        keys[5], keys[11] = "z", "a"
        docs = {key: "word " * (39 - i) for i, key in enumerate(keys)}
        order = [key for key in keys if key not in ("a", "z")]
        order.insert(27, "a")
        order.append("z")
        vectors = {key: [1, i] for i, key in enumerate(order, 1)}
        self.atomic(*(dict(op="put", id=k, text=v) for k, v in docs.items()),
                    *(dict(op="vector", id=k, vector=v) for k, v in vectors.items()))
        expected = reference(docs, vectors, "word", [1, 0])
        self.assertEqual([(h["id"], h["text_rank"], h["vector_rank"], h["score"])
                          for h in expected[18:20]],
                         [("a", 12, 28, float(Fraction(5, 198))), ("z", 6, 39, float(Fraction(5, 198)))])
        for limit in (19, 20):
            hits = self.result("search", "--text", "word", "--vector", "[1,0]", "--limit", str(limit))["hits"]
            self.compare(hits, expected[:limit])
        if (ROOT / ("build/libblooddb.dylib" if sys.platform == "darwin" else "build/libblooddb.so")).exists():
            from bindings.python.blooddb import Database
            self.compare(Database(self.db).search(text="word", vector=[1, 0], limit=19)["hits"], expected[:19])
        if shutil.which("node") and (ROOT / "build/blooddb.wasm").exists():
            script = """
            import {readFileSync} from "node:fs";
            import {openWasm} from "./bindings/node/blooddb.mjs";
            const db = await openWasm({image: readFileSync(process.argv[1])});
            console.log(JSON.stringify(db.search({text: "word", vector: [1, 0]}, {limit: 19}).hits));
            """
            raw = subprocess.check_output(["node", "--input-type=module", "-e", script, self.db], cwd=ROOT)
            self.compare(json.loads(raw), expected[:19])

    def test_rank_all_before_limit_and_filter_before_statistics(self):
        before = self.db.read_bytes()
        for prefix in ("", "p/", "missing"):
            for query in (None, self.vector):
                args = ["--text", self.text, "--prefix", prefix]
                if query:
                    args += ["--vector", json.dumps(query)]
                expected = reference(self.docs, self.vectors, self.text, query, prefix)
                for limit in (1, 10):
                    self.compare(self.result("search", *args, "--limit", str(limit))["hits"], expected[:limit])
        self.assertEqual(before, self.db.read_bytes())
        self.fail_with("ERR_INVALID_VECTOR", "search", "--text", "x", "--vector", "[0]")

    def test_history_on_both_channels(self):
        args = ["--text", self.text, "--vector", json.dumps(self.vector)]
        self.raw("delete", "p/b", "--branch", "draft")
        self.raw("vector", "delete", "p/a", "--branch", "draft")
        self.raw("put", "p/z", "--type", "text", "changed")
        self.raw("vector", "put", "p/c", "[-1,0,0,0]")
        docs, vectors = self.docs.copy(), self.vectors.copy()
        del docs["p/b"], vectors["p/a"]
        self.compare(self.result("search", *args, "--branch", "draft")["hits"],
                     reference(docs, vectors, self.text, self.vector))
        for flag, name in (("--snapshot", "base"), ("--at", "12"), ("--commit", "1")):
            self.compare(self.result("search", *args, flag, name)["hits"],
                         reference(self.docs, self.vectors, self.text, self.vector))
        self.compare(self.result("search", *args, "--at", "2")["hits"],
                     reference(dict(list(self.docs.items())[:2]), {}, self.text, self.vector))
        self.compare(self.result("search", *args)["hits"],
                     reference({**self.docs, "p/z": "changed"}, {**self.vectors, "p/c": [-1, 0, 0, 0]},
                               self.text, self.vector))

    @unittest.skipUnless((ROOT / ("build/libblooddb.dylib" if sys.platform == "darwin" else "build/libblooddb.so")).exists(),
                         "make bindings first")
    def test_python_abi(self):
        from bindings.python.blooddb import Database
        db = Database(self.db)
        for vector in (None, self.vector):
            self.compare(db.search(text=self.text, vector=vector, snapshot="base", prefix="p/")["hits"],
                         reference(self.docs, self.vectors, self.text, vector, "p/"))

    @unittest.skipUnless(shutil.which("node") and (ROOT / "build/blooddb.wasm").exists(), "make wasm first")
    def test_node_and_wasm(self):
        script = """
        import {readFileSync} from "node:fs";
        import {openCli, openWasm} from "./bindings/node/blooddb.mjs";
        const [file, text, vector] = process.argv.slice(1);
        for (const db of [openCli(file), await openWasm({image: readFileSync(file)})]) {
          for (const q of [{text}, {text, vector: JSON.parse(vector)}])
            console.log(JSON.stringify(db.search(q, {at: 12, prefix: "p/"}).hits));
        }
        """
        rows = subprocess.check_output(["node", "--input-type=module", "-e", script, self.db,
                                        self.text, json.dumps(self.vector)], cwd=ROOT).splitlines()
        self.assertEqual(len(rows), 4)
        for row, vector in zip(rows, [None, self.vector] * 2):
            self.compare(json.loads(row), reference(self.docs, self.vectors, self.text, vector, "p/"))
