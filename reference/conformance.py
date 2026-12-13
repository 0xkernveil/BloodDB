#!/usr/bin/env python3
"""Language-agnostic conformance & differential test runner for BloodDB.

Usage today (Stage A — verifies reference oracle against golden scenarios):
    python3 reference/conformance.py --target oracle

Usage post-release (Stage C — verifies compiled Blood binary against golden
scenarios AND runs randomized differential tests against BloodDBOracle):
    python3 reference/conformance.py --target cli --bin ./build/blooddb
    python3 reference/conformance.py --target cli --bin ./build/blooddb --diff --steps 200 --seed 42
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from reference.model import BloodDBError, BloodDBOracle, canonical_json  # noqa: E402


class TargetAdapter:
    def execute(self, step: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class OracleAdapter(TargetAdapter):
    def __init__(self) -> None:
        self.db = BloodDBOracle()

    def execute(self, step: dict[str, Any]) -> dict[str, Any]:
        op = step["op"]
        try:
            if op == "put":
                res = self.db.put(step["id"], step["doc"])
            elif op == "get":
                res = self.db.get(step["id"], rev=step.get("rev"))
            elif op == "history":
                res = self.db.history(step["id"])
            elif op == "delete":
                res = self.db.delete(step["id"])
            elif op == "restore":
                res = self.db.restore(step["id"], rev=step["rev"])
            elif op == "import":
                res = self.db.import_jsonl(
                    step["lines"], id_field=step.get("id_field", "id")
                )
            elif op == "export":
                lines = self.db.export_jsonl(
                    all_revisions=step.get("all_revisions", False)
                )
                res = {"lines": [json.loads(line) for line in lines]}
            else:
                raise ValueError(f"Unknown scenario op: {op}")
            return {"ok": True, "exit_code": 0, "result": res}
        except BloodDBError as exc:
            return {"ok": False, "exit_code": exc.exit_code, "error_code": exc.code}


class CliAdapter(TargetAdapter):
    """Runs the compiled BloodDB CLI against a temporary .bdb file."""

    def __init__(self, bin_path: str, tmpdir: Path) -> None:
        self.bin_path = bin_path
        self.tmpdir = tmpdir
        self.db_path = tmpdir / "conformance.bdb"
        proc = subprocess.run(
            [self.bin_path, "init", str(self.db_path)],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"blooddb init failed ({proc.returncode}): {proc.stderr}")

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.bin_path, *args], capture_output=True, text=True
        )

    def execute(self, step: dict[str, Any]) -> dict[str, Any]:
        op = step["op"]
        if op == "put":
            raw_doc = (
                step["doc"]
                if isinstance(step["doc"], str)
                else json.dumps(step["doc"], ensure_ascii=False)
            )
            proc = self._run(["put", str(self.db_path), str(step["id"]), raw_doc])
        elif op == "get":
            cmd = ["get", str(self.db_path), str(step["id"])]
            if "rev" in step and step["rev"] is not None:
                cmd.extend(["--rev", str(step["rev"])])
            proc = self._run(cmd)
        elif op == "history":
            proc = self._run(["history", str(self.db_path), str(step["id"])])
        elif op == "delete":
            proc = self._run(["delete", str(self.db_path), str(step["id"])])
        elif op == "restore":
            proc = self._run(
                ["restore", str(self.db_path), str(step["id"]), "--rev", str(step["rev"])]
            )
        elif op == "import":
            in_file = self.tmpdir / "import_tmp.jsonl"
            in_file.write_text("\n".join(step["lines"]) + "\n", encoding="utf-8")
            proc = self._run(
                [
                    "import",
                    str(self.db_path),
                    str(in_file),
                    "--id-field",
                    step.get("id_field", "id"),
                ]
            )
        elif op == "export":
            cmd = ["export", str(self.db_path), "--format", "jsonl"]
            if step.get("all_revisions"):
                cmd.append("--all-revisions")
            proc = self._run(cmd)
        else:
            raise ValueError(f"Unknown scenario op: {op}")

        if proc.returncode == 0:
            if op == "export":
                parsed_lines = [
                    json.loads(line)
                    for line in proc.stdout.splitlines()
                    if line.strip()
                ]
                return {"ok": True, "exit_code": 0, "result": {"lines": parsed_lines}}
            return {
                "ok": True,
                "exit_code": 0,
                "result": json.loads(proc.stdout),
            }

        err_code = None
        try:
            err_payload = json.loads(proc.stderr)
            err_code = err_payload.get("error", {}).get("code")
        except Exception:
            err_code = proc.stderr.strip()
        return {
            "ok": False,
            "exit_code": proc.returncode,
            "error_code": err_code,
        }


def run_golden_scenarios(
    target: str,
    bin_path: str | None,
    scenarios_path: Path,
    expected_path: Path,
) -> int:
    scenarios = json.loads(scenarios_path.read_text(encoding="utf-8"))
    expected = json.loads(expected_path.read_text(encoding="utf-8"))

    failures = 0
    for sc in scenarios:
        name = sc["name"]
        exp_steps = expected[name]
        with tempfile.TemporaryDirectory(prefix="blooddb_conf_") as td:
            adapter: TargetAdapter = (
                OracleAdapter()
                if target == "oracle"
                else CliAdapter(bin_path or "", Path(td))
            )
            for idx, (step, exp) in enumerate(zip(sc["steps"], exp_steps)):
                actual = adapter.execute(step)
                if canonical_json(actual) != canonical_json(exp):
                    failures += 1
                    print(f"[FAIL] {name} step {idx} ({step['op']}):")
                    print(f"  expected: {canonical_json(exp)}")
                    print(f"  actual:   {canonical_json(actual)}")
        if failures == 0:
            print(f"[PASS] {name} ({len(sc['steps'])} steps)")
    return failures


def run_differential_fuzz(bin_path: str, *, steps: int, seed: int) -> int:
    rng = random.Random(seed)
    ids = [f"doc-{i}" for i in range(12)]
    oracle = OracleAdapter()
    failures = 0

    with tempfile.TemporaryDirectory(prefix="blooddb_diff_") as td:
        cli = CliAdapter(bin_path, Path(td))
        for step_idx in range(steps):
            choice = rng.choices(
                ["put", "get", "get_rev", "history", "delete", "restore", "export"],
                weights=[35, 20, 15, 10, 10, 8, 2],
                k=1,
            )[0]
            doc_id = rng.choice(ids)
            if choice == "put":
                step: dict[str, Any] = {
                    "op": "put",
                    "id": doc_id,
                    "doc": {
                        "v": rng.randint(0, 1000),
                        "status": rng.choice(["open", "pending", "done"]),
                        "tags": [rng.choice(["a", "b", "c"]) for _ in range(rng.randint(0, 3))],
                    },
                }
            elif choice == "get":
                step = {"op": "get", "id": doc_id}
            elif choice == "get_rev":
                max_r = max(1, oracle.db.latest_rev + 1)
                step = {"op": "get", "id": doc_id, "rev": rng.randint(1, max_r)}
            elif choice == "history":
                step = {"op": "history", "id": doc_id}
            elif choice == "delete":
                step = {"op": "delete", "id": doc_id}
            elif choice == "restore":
                max_r = max(1, oracle.db.latest_rev + 1)
                step = {"op": "restore", "id": doc_id, "rev": rng.randint(1, max_r)}
            else:
                step = {"op": "export", "all_revisions": rng.choice([False, True])}

            exp = oracle.execute(step)
            act = cli.execute(step)
            if canonical_json(exp) != canonical_json(act):
                failures += 1
                print(f"[DIFF FAIL] step {step_idx}: {step}")
                print(f"  oracle: {canonical_json(exp)}")
                print(f"  cli:    {canonical_json(act)}")
                break

    if failures == 0:
        print(f"[PASS] differential fuzz ({steps} steps, seed={seed})")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="BloodDB conformance test runner")
    parser.add_argument("--target", choices=["oracle", "cli"], default="oracle")
    parser.add_argument("--bin", dest="bin_path", help="Path to compiled blooddb binary")
    parser.add_argument(
        "--scenarios",
        type=Path,
        default=ROOT / "tests/fixtures/scenarios.json",
    )
    parser.add_argument(
        "--expected",
        type=Path,
        default=ROOT / "tests/expected/scenarios_expected.json",
    )
    parser.add_argument("--diff", action="store_true", help="Run differential fuzzing (CLI only)")
    parser.add_argument("--steps", type=int, default=200)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    if args.target == "cli" and not args.bin_path:
        parser.error("--bin is required when --target=cli")

    failures = run_golden_scenarios(
        args.target, args.bin_path, args.scenarios, args.expected
    )
    if args.diff and args.target == "cli" and failures == 0:
        failures += run_differential_fuzz(args.bin_path, steps=args.steps, seed=args.seed)

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
