"""Independent checks for term statistics, rank contributions and channel absence."""
import math

from native import StoreCase


class Explanations(StoreCase):
    def setUp(self):
        super().setUp()
        self.db = self.dir / "explanations.bdb"
        self.raw("init", "--memory")
        self.atomic(dict(op="put", id="a", doc={"s": "\u0401\u0416 \u0451\u0436 café", "ok": True}),
                    dict(op="put", id="b", doc={"s": "CAFÉ", "ok": True}),
                    dict(op="put", id="c", doc={"s": "unused other", "ok": True}),
                    dict(op="put", id="d", doc={"ok": True}),
                    dict(op="put", id="x", doc={"s": "\u0451\u0436 \u0451\u0436 \u0451\u0436", "ok": False}),
                    dict(op="vector", id="a", vector=[3, 4]),
                    dict(op="vector", id="c", vector=[1, 0]),
                    dict(op="vector", id="d", vector=[-1, 0]),
                    dict(op="vector", id="orphan", vector=[0, 1]))
        self.raw("snapshot", "create", "base")

    def compare_hits(self, *args):
        before = self.db.read_bytes()
        original = self.result(*args)
        explained = self.result(*args, "--explain")
        self.assertEqual(self.result(*args, "--explain"), explained)
        self.assertEqual([dict((k, v) for k, v in h.items() if k != "explain") for h in explained["hits"]],
                         original["hits"])
        self.assertEqual(before, self.db.read_bytes())
        return {h["id"]: h for h in explained["hits"]}

    def test_exact_filtered_tf_df_and_idf(self):
        hits = self.compare_hits("search", "--text", "\u0451\u0436 \u0401\u0436 CAFÉ missing", "--where", "ok=true")
        self.assertEqual(list(hits), ["a", "b"])
        for key, counts, length in (("a", (2, 1, 0), 3), ("b", (0, 1, 0), 1)):
            hit = hits[key]
            explanation = hit["explain"]
            self.assertIsNone(explanation["rrf"])
            self.assertIsNone(explanation["cosine"])
            bm = explanation["bm25"]
            self.assertEqual((bm["documents"], bm["doc_len"], bm["avg_doc_len"]), (4, length, 1.5))
            self.assertEqual([t["term"] for t in bm["terms"]], ["\u0451\u0436", "café", "missing"])
            for part, df, tf in zip(bm["terms"], (1, 2, 0), counts, strict=True):
                self.assertEqual((part["tf"], part["df"]), (tf, df))
                self.assertAlmostEqual(part["idf"], math.log(5 / (df + 0.5)))
                self.assertAlmostEqual(part["contribution"],
                                       part["idf"] * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / 1.5)))
            self.assertEqual(sum(sorted(t["contribution"] for t in bm["terms"])), hit["score"])

    def test_hybrid_ranks_lengths_and_missing_channels(self):
        self.raw("delete", "a")
        hits = self.compare_hits("search", "--text", "\u0451\u0436 café", "--vector", "[1,0]", "--snapshot", "base")
        self.assertEqual(hits["c"]["explain"]["bm25"]["doc_len"], 2)
        self.assertEqual(hits["d"]["explain"]["bm25"]["doc_len"], 0)
        self.assertIsNone(hits["orphan"]["explain"]["bm25"]["doc_len"])
        self.assertAlmostEqual(hits["a"]["explain"]["cosine"], 0.6)
        for hit in hits.values():
            info = hit["explain"]
            self.assertEqual(info["cosine"], hit["vector_score"])
            rrf = info["rrf"]
            self.assertEqual(rrf["k"], 60)
            for channel in ("text", "vector"):
                rank = hit[channel + "_rank"]
                self.assertEqual(rrf[channel], 1 / (60 + rank) if rank else 0)
            self.assertAlmostEqual(rrf["text"] + rrf["vector"], hit["score"], places=15)
            self.assertEqual(sum(sorted(t["contribution"] for t in info["bm25"]["terms"])), hit["text_score"] or 0)

    def test_vector_only_and_empty_text_corpus(self):
        vector = self.compare_hits("vector", "search", "--id", "c", "--limit", "3")
        for hit in vector.values():
            self.assertEqual(hit["explain"], {"cosine": hit["score"], "bm25": None, "rrf": None})
        hits = self.compare_hits("search", "--text", "hit", "--vector", "[1,0]", "--prefix", "orphan")
        bm = hits["orphan"]["explain"]["bm25"]
        self.assertEqual((bm["documents"], bm["doc_len"], bm["avg_doc_len"]), (0, None, 0))
        self.assertEqual(bm["terms"][0]["contribution"], 0)

    def test_explain_has_no_operand_and_is_rejected_outside_search(self):
        for args in (("search", "--text", "q", "--explain"), ("vector", "search", "[1]", "--explain"),
                     ("vector", "get", "a"), ("edge", "list", "a"),
                     ("eval", "--suite-stdin", "--compare", "branch:main", "snapshot:base")):
            self.fail_with("ERR_INVALID_ARG", *args, "--explain")
