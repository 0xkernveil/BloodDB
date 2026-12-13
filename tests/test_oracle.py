"""Automated unit, golden, corruption, and property tests for BloodDB oracle."""

from __future__ import annotations

import json
from pathlib import Path
import random
import unittest

from reference.conformance import run_golden_scenarios
from reference.model import (
    BloodDBError,
    BloodDBOracle,
    MAX_ID_BYTES,
    MAX_JSON_DEPTH,
    canonical_json,
    normalized_lines_sha256,
)

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests/fixtures"
EXPECTED = ROOT / "tests/expected"


class TestGoldenConformance(unittest.TestCase):
    def test_golden_scenarios_match_expected(self) -> None:
        failures = run_golden_scenarios(
            target="oracle",
            bin_path=None,
            scenarios_path=FIXTURES / "scenarios.json",
            expected_path=EXPECTED / "scenarios_expected.json",
        )
        self.assertEqual(failures, 0)

    def test_tiny_events_fixture_import_and_history(self) -> None:
        db = BloodDBOracle()
        lines = (FIXTURES / "tiny_events.jsonl").read_text(encoding="utf-8").splitlines()
        res = db.import_jsonl(lines, id_field="id")
        self.assertEqual(res, {"imported": 5, "latest_rev": 5})
        self.assertEqual(db.get("task-1")["doc"]["status"], "in_progress")
        self.assertEqual(db.get("task-1", rev=1)["doc"]["status"], "open")
        self.assertEqual(len(db.history("task-1")["revisions"]), 2)

    def test_edge_cases_fixture(self) -> None:
        db = BloodDBOracle()
        lines = (FIXTURES / "edge_cases.jsonl").read_text(encoding="utf-8").splitlines()
        res = db.import_jsonl(lines, id_field="id")
        self.assertEqual(res["imported"], 5)
        self.assertEqual(db.get("unicode-🔥-ключ")["doc"]["text"], "Привет, мир! 日本語 🚀")
        self.assertEqual(db.get("numbers-edge")["doc"]["pos"], 9223372036854775807)
        self.assertEqual(db.get("numbers-edge")["doc"]["neg"], -9223372036854775808)
        self.assertIn("  spaced-id  ", [json.loads(x)["id"] for x in db.export_jsonl()])


class TestValidationAndLimits(unittest.TestCase):
    def test_corrupt_inputs_rejected(self) -> None:
        lines = (FIXTURES / "corrupt_inputs.jsonl").read_text(encoding="utf-8").splitlines()
        for raw_line in lines:
            if not raw_line.strip():
                continue
            db = BloodDBOracle()
            with self.assertRaises(BloodDBError, msg=f"Should reject line: {raw_line}"):
                db.import_jsonl([raw_line], id_field="id")

    def test_id_size_and_control_char_limits(self) -> None:
        db = BloodDBOracle()
        ok_id = "x" * MAX_ID_BYTES
        self.assertEqual(db.put(ok_id, {"ok": True})["rev"], 1)

        too_long = "x" * (MAX_ID_BYTES + 1)
        with self.assertRaises(BloodDBError) as ctx:
            db.put(too_long, {"ok": False})
        self.assertEqual(ctx.exception.code, "ERR_LIMIT_EXCEEDED")

        for bad in ["", "a\x00b", "a\nb", "a\rb"]:
            with self.assertRaises(BloodDBError) as ctx2:
                db.put(bad, {"ok": False})
            self.assertEqual(ctx2.exception.code, "ERR_INVALID_ID")

    def test_doc_size_and_utf8_limits(self) -> None:
        db = BloodDBOracle(max_doc_bytes=64)
        with self.assertRaises(BloodDBError) as ctx:
            db.put("big", {"payload": "a" * 100})
        self.assertEqual(ctx.exception.code, "ERR_LIMIT_EXCEEDED")

        with self.assertRaises(BloodDBError) as ctx2:
            db.put("bad-utf8", b'{"a":"\xff"}')
        self.assertEqual(ctx2.exception.code, "ERR_INVALID_JSON")

    def test_json_nesting_depth_limit(self) -> None:
        db = BloodDBOracle()
        # Build object with exact depth == MAX_JSON_DEPTH (allowed)
        ok_doc: dict = {}
        cur = ok_doc
        for _ in range(MAX_JSON_DEPTH - 1):
            nxt: dict = {}
            cur["a"] = nxt
            cur = nxt
        self.assertEqual(db.put("depth-ok", ok_doc)["rev"], 1)

        # One level deeper (rejected)
        bad_doc = {"a": ok_doc}
        with self.assertRaises(BloodDBError) as ctx:
            db.put("depth-bad", bad_doc)
        self.assertEqual(ctx.exception.code, "ERR_LIMIT_EXCEEDED")

    def test_partial_import_prefix_semantics(self) -> None:
        db = BloodDBOracle()
        lines = [
            '{"id":"ok-1","v":1}',
            '{"id":"ok-2","v":2}',
            '{"id":"bad","v":1,"v":2}',
            '{"id":"never-reached","v":4}',
        ]
        with self.assertRaises(BloodDBError) as ctx:
            db.import_jsonl(lines, id_field="id")
        self.assertEqual(ctx.exception.code, "ERR_DUPLICATE_KEY")
        self.assertEqual(db.latest_rev, 2)
        self.assertEqual(db.get("ok-2")["doc"]["v"], 2)
        with self.assertRaises(BloodDBError):
            db.get("never-reached")


class TestPropertyInvariants(unittest.TestCase):
    def test_random_operation_invariants_monotonic_and_immutable(self) -> None:
        rng = random.Random(20261213)
        db = BloodDBOracle()
        ids = [f"k-{i}" for i in range(15)]

        # Snapshot of all past (id, rev) -> canonical result (or None for NOT_FOUND)
        historical_snapshots: dict[tuple[str, int], str | None] = {}

        for _ in range(250):
            prev_rev = db.latest_rev
            op = rng.choices(["put", "delete", "restore"], weights=[60, 20, 20], k=1)[0]
            doc_id = rng.choice(ids)

            if op == "put":
                doc = {
                    "n": rng.randint(-1000, 1000),
                    "s": rng.choice(["alpha", "beta", "gamma"]),
                    "nested": {"flag": rng.choice([True, False, None])},
                }
                res = db.put(doc_id, doc)
                self.assertEqual(res["rev"], prev_rev + 1)
                self.assertEqual(db.get(doc_id)["doc"], doc)
            elif op == "delete":
                try:
                    res = db.delete(doc_id)
                    self.assertEqual(res["rev"], prev_rev + 1)
                    with self.assertRaises(BloodDBError) as ctx:
                        db.get(doc_id)
                    self.assertEqual(ctx.exception.code, "ERR_NOT_FOUND")
                except BloodDBError as exc:
                    self.assertEqual(exc.code, "ERR_NOT_FOUND")
                    self.assertEqual(db.latest_rev, prev_rev)
            elif op == "restore" and prev_rev >= 1:
                target_rev = rng.randint(1, prev_rev)
                try:
                    expected_doc = db.get(doc_id, rev=target_rev)["doc"]
                    res = db.restore(doc_id, rev=target_rev)
                    self.assertEqual(res["rev"], prev_rev + 1)
                    self.assertEqual(db.get(doc_id)["doc"], expected_doc)
                except BloodDBError as exc:
                    self.assertEqual(exc.code, "ERR_NOT_FOUND")
                    self.assertEqual(db.latest_rev, prev_rev)

            # Record current snapshot for sampled ID at new latest_rev
            cur_rev = db.latest_rev
            if cur_rev > prev_rev:
                try:
                    val = canonical_json(db.get(doc_id, rev=cur_rev)["doc"])
                except BloodDBError:
                    val = None
                historical_snapshots[(doc_id, cur_rev)] = val

                # Verify immutability of 5 random past observations
                sample_keys = rng.sample(
                    list(historical_snapshots.keys()),
                    k=min(5, len(historical_snapshots)),
                )
                for sid, srev in sample_keys:
                    expected_val = historical_snapshots[(sid, srev)]
                    try:
                        actual_val = canonical_json(db.get(sid, rev=srev)["doc"])
                    except BloodDBError:
                        actual_val = None
                    self.assertEqual(
                        actual_val,
                        expected_val,
                        f"Historical state mutated for ({sid}, rev={srev})",
                    )

        # Deterministic export hash stability
        export1 = db.export_jsonl(all_revisions=False)
        export2 = db.export_jsonl(all_revisions=False)
        self.assertEqual(normalized_lines_sha256(export1), normalized_lines_sha256(export2))


if __name__ == "__main__":
    unittest.main()
