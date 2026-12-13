#!/usr/bin/env python3
"""Single-command reproducible baseline benchmark runner for BloodDB.

Hardened post-audit:
- Validates cached dataset manifest seed before reusing datasets.
- Executes EVERY SQLite configuration in a fresh isolated child process for
  accurate per-engine peak RSS (`ru_maxrss`).
- Benchmarks compact single-table `history_only` alongside `dual_table` and
  `current_only`, plus explicit macOS `PRAGMA fullfsync = ON` (`FULL_FULLFSYNC`).
- Verifies full canonical SHA-256 output parity across all engines.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import sqlite3
import statistics
import subprocess
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from benchmarks.baselines.jsonl_baseline import run_jsonl_baseline  # noqa: E402
from benchmarks.generate import (  # noqa: E402
    DATA_DIR,
    generate_documents_profile,
    generate_history_profile,
)

RESULTS_DIR = ROOT / "benchmarks/results"
SQLITE_WORKER = ROOT / "benchmarks/baselines/sqlite_baseline.py"


def _cmd_out(cmd: list[str]) -> str:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        return res.stdout.strip() if res.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


def collect_environment_metadata() -> dict[str, Any]:
    cpu = _cmd_out(["sysctl", "-n", "machdep.cpu.brand_string"]) if sys.platform == "darwin" else platform.processor()
    mem_bytes_raw = _cmd_out(["sysctl", "-n", "hw.memsize"]) if sys.platform == "darwin" else "0"
    mem_gib = round(int(mem_bytes_raw) / (1024**3), 1) if mem_bytes_raw.isdigit() else None
    os_ver = _cmd_out(["sw_vers", "-productVersion"]) if sys.platform == "darwin" else platform.release()
    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "os": f"{platform.system()} {os_ver} ({platform.machine()})",
        "cpu": cpu,
        "ram_gib": mem_gib,
        "python_version": platform.python_version(),
        "sqlite_version": sqlite3.sqlite_version,
        "cache_state": "warm_repeated_after_warmup_isolated_subprocess",
        "notes": (
            "Each SQLite configuration runs in an isolated child process for genuine peak RSS. "
            "FULL uses PRAGMA synchronous=FULL (fullfsync=OFF); FULL_FULLFSYNC adds PRAGMA fullfsync=ON (true macOS F_FULLFSYNC). "
            "Python loop + json.loads overhead is included in SQLite timings; native SQLite C/CLI comparison is required at G3."
        ),
    }


def _median_summary(runs: list[float]) -> dict[str, float]:
    s = sorted(runs)
    return {
        "median": round(statistics.median(s), 4),
        "min": round(s[0], 4),
        "max": round(s[-1], 4),
        "runs": len(s),
    }


def _manifest_matches(manifest_path: Path, seed: int) -> bool:
    if not manifest_path.exists():
        return False
    try:
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
        return m.get("seed") == seed
    except Exception:
        return False


def ensure_profile_data(profile: str, seed: int) -> tuple[Path, Path]:
    if profile == "smoke":
        docs_dir = DATA_DIR / "smoke_docs"
        hist_dir = DATA_DIR / "smoke_history"
        if not _manifest_matches(docs_dir / "manifest.json", seed):
            generate_documents_profile("smoke_docs", num_docs=1_000, seed=seed, lookup_count=500)
        if not _manifest_matches(hist_dir / "manifest.json", seed):
            generate_history_profile("smoke_history", unique_ids=200, versions_per_id=5, seed=seed, query_count=200)
        return docs_dir, hist_dir

    docs_dir = DATA_DIR / "standard_100k"
    hist_dir = DATA_DIR / "history_10k_x10"
    if not _manifest_matches(docs_dir / "manifest.json", seed):
        generate_documents_profile("standard_100k", num_docs=100_000, seed=seed, lookup_count=1_000)
    if not _manifest_matches(hist_dir / "manifest.json", seed):
        generate_history_profile("history_10k_x10", unique_ids=10_000, versions_per_id=10, seed=seed, query_count=1_000)
    return docs_dir, hist_dir


def _run_sqlite_worker(args: list[str]) -> dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, str(SQLITE_WORKER), *args],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"SQLite worker failed ({proc.returncode}): {proc.stderr}")
    return json.loads(proc.stdout)


def run_suite(profile: str, seed: int) -> dict[str, Any]:
    docs_dir, hist_dir = ensure_profile_data(profile, seed)
    docs_manifest = json.loads((docs_dir / "manifest.json").read_text(encoding="utf-8"))
    hist_manifest = json.loads((hist_dir / "manifest.json").read_text(encoding="utf-8"))

    env = collect_environment_metadata()
    iters = 10 if profile == "smoke" else 5

    docs_results: list[dict[str, Any]] = []
    hist_results: list[dict[str, Any]] = []
    b5_results: list[dict[str, Any]] = []

    b2_hashes: set[str] = set()
    b3_hashes: set[str] = set()
    b4_hist_hashes: set[str] = set()
    b4_rev_hashes: set[str] = set()

    # 1) JSONL unindexed reference (separate temp dir)
    with tempfile.TemporaryDirectory(prefix=f"blooddb_jsonl_{profile}_") as td:
        wd = Path(td)
        sample_q = 10 if profile == "standard" else 25
        run_jsonl_baseline(
            docs_jsonl=docs_dir / "docs.jsonl",
            lookups_json=docs_dir / "lookups.json",
            work_dir=wd,
            sample_lookups=sample_q,
        )
        jsonl_runs = [
            run_jsonl_baseline(
                docs_jsonl=docs_dir / "docs.jsonl",
                lookups_json=docs_dir / "lookups.json",
                work_dir=wd,
                sample_lookups=sample_q,
            )
            for _ in range(iters)
        ]
    b2_hashes.add(jsonl_runs[-1]["b2_scan_project"]["output_sha256"])
    jsonl_summary = {
        "engine": "jsonl_python_unindexed",
        "schema_mode": "unindexed_flat",
        "sync_mode": "OS_BUFFERED",
        "b1_import_s": _median_summary([r["b1_validate_copy"]["elapsed_s"] for r in jsonl_runs]),
        "b1_mb_per_s_median": round(statistics.median([r["b1_validate_copy"]["mb_per_s"] for r in jsonl_runs]), 2),
        "b1_docs_per_s_median": round(statistics.median([r["b1_validate_copy"]["docs_per_s"] for r in jsonl_runs]), 1),
        "b2_scan_s": _median_summary([r["b2_scan_project"]["elapsed_s"] for r in jsonl_runs]),
        "b2_output_sha256": jsonl_runs[-1]["b2_scan_project"]["output_sha256"],
        "b3_lookup_p50_us": round(statistics.median([r["b3_linear_scan_sample"]["p50_ms"] for r in jsonl_runs]) * 1000.0, 2),
        "b3_lookup_p95_us": round(statistics.median([r["b3_linear_scan_sample"]["p95_ms"] for r in jsonl_runs]) * 1000.0, 2),
        "b3_sample_queries": sample_q,
        "disk_bytes_closed": jsonl_runs[-1]["disk_bytes"],
        "note": jsonl_runs[-1]["note"],
    }

    # 2) Isolated-process SQLite documents matrix (current_only, compact history_only, dual_table)
    docs_matrix = [
        ("text", "current_only", "NORMAL"),
        ("jsonb", "current_only", "NORMAL"),
        ("text", "history_only", "OFF"),
        ("jsonb", "history_only", "OFF"),
        ("text", "history_only", "NORMAL"),
        ("jsonb", "history_only", "NORMAL"),
        ("text", "history_only", "FULL"),
        ("jsonb", "history_only", "FULL"),
        ("jsonb", "history_only", "FULL_FULLFSYNC"),
        ("jsonb", "dual_table", "NORMAL"),
        ("jsonb", "dual_table", "FULL"),
    ]
    for fmt, schema, sync in docs_matrix:
        res = _run_sqlite_worker(
            [
                "--mode", "docs",
                "--input", str(docs_dir / "docs.jsonl"),
                "--queries", str(docs_dir / "lookups.json"),
                "--format", fmt,
                "--schema", schema,
                "--sync", sync,
                "--iters", str(iters),
            ]
        )
        b2_hashes.add(res["b2_output_sha256"])
        b3_hashes.add(res["b3_output_sha256"])
        docs_results.append(res)

    # 3) Isolated-process B4 history matrix (compact history_only + dual_table)
    hist_matrix = [
        ("text", "history_only", "OFF"),
        ("text", "history_only", "NORMAL"),
        ("text", "history_only", "FULL"),
        ("jsonb", "history_only", "OFF"),
        ("jsonb", "history_only", "NORMAL"),
        ("jsonb", "history_only", "FULL"),
        ("jsonb", "history_only", "FULL_FULLFSYNC"),
        ("jsonb", "dual_table", "NORMAL"),
        ("jsonb", "dual_table", "FULL"),
    ]
    for fmt, schema, sync in hist_matrix:
        res = _run_sqlite_worker(
            [
                "--mode", "history",
                "--input", str(hist_dir / "mutations.jsonl"),
                "--queries", str(hist_dir / "history_queries.json"),
                "--format", fmt,
                "--schema", schema,
                "--sync", sync,
                "--iters", str(iters),
            ]
        )
        b4_hist_hashes.add(res["history_output_sha256"])
        b4_rev_hashes.add(res["get_rev_output_sha256"])
        hist_results.append(res)

    # 4) Isolated-process B5 batch scaling on compact history_only sqlite_jsonb (incl. FULL_FULLFSYNC!)
    for sync in ("OFF", "NORMAL", "FULL", "FULL_FULLFSYNC"):
        for bs in (1, 100, 1000, 10000):
            if profile == "smoke":
                limit_docs = 50 if (sync == "FULL_FULLFSYNC" and bs == 1) else (200 if (sync == "FULL" and bs == 1) else 1000)
            else:
                if bs == 1:
                    limit_docs = 50 if sync == "FULL_FULLFSYNC" else (200 if sync == "FULL" else 2000)
                else:
                    limit_docs = 10000
            res = _run_sqlite_worker(
                [
                    "--mode", "b5",
                    "--input", str(docs_dir / "docs.jsonl"),
                    "--format", "jsonb",
                    "--schema", "history_only",
                    "--sync", sync,
                    "--batch-size", str(bs),
                    "--max-docs", str(limit_docs),
                    "--iters", "3",
                ]
            )
            b5_results.append(res)

    if len(b2_hashes) != 1:
        raise RuntimeError(f"B2 projection SHA-256 mismatch across engines: {b2_hashes}")
    if len(b3_hashes) != 1:
        raise RuntimeError(f"B3 point lookup SHA-256 mismatch across engines: {b3_hashes}")
    if len(b4_hist_hashes) != 1 or len(b4_rev_hashes) != 1:
        raise RuntimeError("B4 full-content history/time-travel SHA-256 mismatch across engines")

    return {
        "profile": profile,
        "seed": seed,
        "iterations": iters,
        "environment": env,
        "datasets": {"documents": docs_manifest, "history": hist_manifest},
        "parity_verified": {
            "b2_scan_project_sha256": next(iter(b2_hashes)),
            "b3_point_lookup_sha256": next(iter(b3_hashes)),
            "b4_full_history_sha256": next(iter(b4_hist_hashes)),
            "b4_full_get_rev_sha256": next(iter(b4_rev_hashes)),
        },
        "jsonl_reference": jsonl_summary,
        "documents_baselines": docs_results,
        "history_baselines": hist_results,
        "batch_scaling_b5": b5_results,
    }


def write_outputs(profile: str, report: dict[str, Any]) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    json_path = RESULTS_DIR / f"{profile}_latest.json"
    csv_path = RESULTS_DIR / f"{profile}_latest.csv"
    md_path = RESULTS_DIR / f"{profile}_summary.md"

    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "engine",
                "schema_mode",
                "sync_mode",
                "fullfsync_pragma",
                "b1_median_s",
                "b1_docs_per_s",
                "b1_mb_per_s",
                "b2_median_s",
                "b3_p50_us",
                "b3_p95_us",
                "b6_pure_open_ms",
                "disk_bytes_active",
                "disk_bytes_closed",
                "peak_rss_mib",
            ]
        )
        jr = report["jsonl_reference"]
        writer.writerow(
            [
                jr["engine"],
                jr["schema_mode"],
                jr["sync_mode"],
                "",
                jr["b1_import_s"]["median"],
                jr["b1_docs_per_s_median"],
                jr["b1_mb_per_s_median"],
                jr["b2_scan_s"]["median"],
                jr["b3_lookup_p50_us"],
                jr["b3_lookup_p95_us"],
                "",
                jr["disk_bytes_closed"],
                jr["disk_bytes_closed"],
                "",
            ]
        )
        for r in report["documents_baselines"]:
            writer.writerow(
                [
                    r["engine"],
                    r["schema_mode"],
                    r["sync_mode"],
                    r["pragmas"]["fullfsync"],
                    r["b1_import_s"]["median"],
                    r["b1_docs_per_s_median"],
                    r["b1_mb_per_s_median"],
                    r["b2_scan_s"]["median"],
                    r["b3_p50_us_median"],
                    r["b3_p95_us_median"],
                    r["b6_pure_open_ms_median"],
                    r["disk_bytes_active"],
                    r["disk_bytes_closed"],
                    r["peak_rss_mib"],
                ]
            )

    env = report["environment"]
    doc_m = report["datasets"]["documents"]
    hist_m = report["datasets"]["history"]
    lines = [
        f"# Baseline Benchmark Summary (`{profile}` — Hardened Post-Audit)",
        "",
        f"- **Timestamp (UTC):** {env['timestamp_utc']}",
        f"- **Hardware / OS:** {env['cpu']}, {env['ram_gib']} GiB RAM, {env['os']}",
        f"- **Toolchain:** Python {env['python_version']}, SQLite {env['sqlite_version']} (WAL + native JSONB)",
        f"- **Execution:** {report['iterations']} timed runs after warmup; **isolated child process per configuration** for accurate peak RSS",
        f"- **Documents dataset:** `{doc_m['profile']}` ({doc_m['num_docs']:,} docs, {doc_m['files']['docs.jsonl']['bytes'] / (1024*1024):.2f} MiB, SHA-256 `{doc_m['files']['docs.jsonl']['sha256'][:12]}...`)",
        f"- **History dataset:** `{hist_m['profile']}` ({hist_m['total_ops']:,} ops = {hist_m['unique_ids']:,} IDs × {hist_m['versions_per_id']} versions, {hist_m['tombstones']:,} tombstones)",
        f"- **Full-Content SHA-256 Parity:** VERIFIED (`B2={report['parity_verified']['b2_scan_project_sha256'][:12]}`, `B3={report['parity_verified']['b3_point_lookup_sha256'][:12]}`, `B4_hist={report['parity_verified']['b4_full_history_sha256'][:12]}`, `B4_rev={report['parity_verified']['b4_full_get_rev_sha256'][:12]}`)",
        "",
        "## B1 / B2 / B3 / B6 — Documents Workload",
        "",
        "| Engine | Schema | Sync (`fullfsync`) | B1 Import (s) | B1 docs/s | B2 Scan (s) | B3 p50/p95 (µs) | B6 Open (ms) | Disk Closed (MiB) | Isolated RSS (MiB) |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    jr = report["jsonl_reference"]
    lines.append(
        f"| `{jr['engine']}` | unindexed | OS_BUF | {jr['b1_import_s']['median']} | {jr['b1_docs_per_s_median']:,.1f} | {jr['b2_scan_s']['median']} | {jr['b3_lookup_p50_us']:,.0f} / {jr['b3_lookup_p95_us']:,.0f} *(n={jr['b3_sample_queries']})* | — | {jr['disk_bytes_closed'] / (1024*1024):.2f} | — |"
    )
    for r in report["documents_baselines"]:
        ff = r["pragmas"]["fullfsync"]
        lines.append(
            f"| `{r['engine']}` | `{r['schema_mode']}` | {r['sync_mode']} (`{ff}`) | {r['b1_import_s']['median']} | {r['b1_docs_per_s_median']:,.1f} | {r['b2_scan_s']['median']} | {r['b3_p50_us_median']} / {r['b3_p95_us_median']} | {r['b6_pure_open_ms_median']} | {r['disk_bytes_closed'] / (1024*1024):.2f} | {r['peak_rss_mib']} |"
        )

    lines.extend(
        [
            "",
            "## B4 — Versioned History & Time-Travel Workload",
            "",
            "| Engine | Schema | Sync (`fullfsync`) | Write (s) | Mutations/s | `history(id)` p50/p95 (µs) | `get(id, rev)` p50/p95 (µs) | Disk Closed (MiB) | Isolated RSS (MiB) |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in report["history_baselines"]:
        ff = r["pragmas"]["fullfsync"]
        lines.append(
            f"| `{r['engine']}` | `{r['schema_mode']}` | {r['sync_mode']} (`{ff}`) | {r['write_elapsed_s']['median']} | {r['mutations_per_s_median']:,.1f} | {r['history_p50_us']} / {r['history_p95_us']} | {r['get_rev_p50_us']} / {r['get_rev_p95_us']} | {r['disk_bytes_closed'] / (1024*1024):.2f} | {r['peak_rss_mib']} |"
        )

    lines.extend(
        [
            "",
            "## B5 — Batch Commit Scaling (`sqlite_jsonb`, `history_only` schema, with warmup)",
            "",
            "| Sync (`fullfsync`) | Batch Size | Docs | Throughput (docs/s) | ms / commit |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for r in report["batch_scaling_b5"]:
        ff = r["pragmas"]["fullfsync"]
        lines.append(
            f"| {r['sync_mode']} (`{ff}`) | {r['batch_size']} | {r['docs']} | {r['docs_per_s_median']:,.1f} | {r['ms_per_commit_median']} |"
        )

    lines.extend(
        [
            "",
            "### Methodological Disclosures",
            "- BloodDB itself is **not** included above (Blood compiler not yet released as of 2026-12-13).",
            "- `FULL` (`fullfsync=0`) syncs the WAL via POSIX `fsync()`; `FULL_FULLFSYNC` (`fullfsync=1`) invokes macOS `fcntl(F_FULLFSYNC)` physical write-cache flush.",
            "- Python `json.loads` + loop overhead is part of the SQLite timings above; Gate G3 requires native SQLite C/CLI comparison as well as BloodDB CLI end-to-end open-time benchmarks.",
            "",
        ]
    )
    md_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run reproducible BloodDB baseline benchmarks")
    parser.add_argument("--profile", choices=["smoke", "standard"], default="smoke")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    report = run_suite(args.profile, args.seed)
    write_outputs(args.profile, report)
    print(f"Saved results to {RESULTS_DIR}/{args.profile}_summary.md")
    print((RESULTS_DIR / f"{args.profile}_summary.md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
