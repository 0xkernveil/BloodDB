#!/usr/bin/env python3
"""Single-command reproducible baseline benchmark runner for BloodDB.

Generates deterministic datasets (if missing), executes SQLite TEXT, SQLite JSONB,
and JSONL baselines with warmup + repeated runs, verifies cryptographic output
hash parity across engines, and saves raw JSON, CSV, and Markdown summary reports.

Usage:
    python3 benchmarks/run_baselines.py --profile smoke
    python3 benchmarks/run_baselines.py --profile standard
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
from benchmarks.baselines.sqlite_baseline import (  # noqa: E402
    run_batch_scaling_benchmark,
    run_documents_benchmark,
    run_history_benchmark,
)
from benchmarks.generate import (  # noqa: E402
    DATA_DIR,
    generate_documents_profile,
    generate_history_profile,
)

RESULTS_DIR = ROOT / "benchmarks/results"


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
        "cache_state": "warm_repeated_after_warmup",
        "notes": "Fanless MacBook Air M4 thermal throttling possible on sustained runs; SQLite FULL uses F_FULLFSYNC on macOS.",
    }


def _median_summary(runs: list[float]) -> dict[str, float]:
    s = sorted(runs)
    return {
        "median": round(statistics.median(s), 4),
        "min": round(s[0], 4),
        "max": round(s[-1], 4),
        "runs": len(s),
    }


def ensure_profile_data(profile: str, seed: int) -> tuple[Path, Path]:
    if profile == "smoke":
        docs_dir = DATA_DIR / "smoke_docs"
        hist_dir = DATA_DIR / "smoke_history"
        if not (docs_dir / "manifest.json").exists():
            generate_documents_profile("smoke_docs", num_docs=1_000, seed=seed, lookup_count=500)
        if not (hist_dir / "manifest.json").exists():
            generate_history_profile("smoke_history", unique_ids=200, versions_per_id=5, seed=seed, query_count=200)
        return docs_dir, hist_dir

    docs_dir = DATA_DIR / "standard_100k"
    hist_dir = DATA_DIR / "history_10k_x10"
    if not (docs_dir / "manifest.json").exists():
        generate_documents_profile("standard_100k", num_docs=100_000, seed=seed, lookup_count=1_000)
    if not (hist_dir / "manifest.json").exists():
        generate_history_profile("history_10k_x10", unique_ids=10_000, versions_per_id=10, seed=seed, query_count=1_000)
    return docs_dir, hist_dir


def run_suite(profile: str, seed: int) -> dict[str, Any]:
    docs_dir, hist_dir = ensure_profile_data(profile, seed)
    docs_manifest = json.loads((docs_dir / "manifest.json").read_text(encoding="utf-8"))
    hist_manifest = json.loads((hist_dir / "manifest.json").read_text(encoding="utf-8"))

    env = collect_environment_metadata()
    iters = 10 if profile == "smoke" else 5
    b5_docs = 500 if profile == "smoke" else 2_000

    docs_results: list[dict[str, Any]] = []
    hist_results: list[dict[str, Any]] = []
    b5_results: list[dict[str, Any]] = []

    b2_hashes: set[str] = set()
    b3_hashes: set[str] = set()
    b4_hist_hashes: set[str] = set()
    b4_rev_hashes: set[str] = set()

    with tempfile.TemporaryDirectory(prefix=f"blooddb_bench_{profile}_") as td:
        work_dir = Path(td)

        # 1) JSONL unindexed reference
        jsonl_runs = []
        # warmup
        run_jsonl_baseline(
            docs_jsonl=docs_dir / "docs.jsonl",
            lookups_json=docs_dir / "lookups.json",
            work_dir=work_dir,
            sample_lookups=10 if profile == "standard" else 25,
        )
        for _ in range(iters):
            jsonl_runs.append(
                run_jsonl_baseline(
                    docs_jsonl=docs_dir / "docs.jsonl",
                    lookups_json=docs_dir / "lookups.json",
                    work_dir=work_dir,
                    sample_lookups=10 if profile == "standard" else 25,
                )
            )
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
            "disk_bytes": jsonl_runs[-1]["disk_bytes"],
            "note": jsonl_runs[-1]["note"],
        }

        # 2) SQLite TEXT & JSONB across schemas & durability modes
        matrix = [
            ("text", "current_only", "NORMAL"),
            ("jsonb", "current_only", "NORMAL"),
            ("text", "versioned", "OFF"),
            ("jsonb", "versioned", "OFF"),
            ("text", "versioned", "NORMAL"),
            ("jsonb", "versioned", "NORMAL"),
            ("text", "versioned", "FULL"),
            ("jsonb", "versioned", "FULL"),
        ]
        for fmt, schema, sync in matrix:
            # 1 warmup run
            run_documents_benchmark(
                docs_jsonl=docs_dir / "docs.jsonl",
                lookups_json=docs_dir / "lookups.json",
                work_dir=work_dir,
                storage_format=fmt,
                schema_mode=schema,
                sync_mode=sync,
            )
            runs = [
                run_documents_benchmark(
                    docs_jsonl=docs_dir / "docs.jsonl",
                    lookups_json=docs_dir / "lookups.json",
                    work_dir=work_dir,
                    storage_format=fmt,
                    schema_mode=schema,
                    sync_mode=sync,
                )
                for _ in range(iters)
            ]
            last = runs[-1]
            b2_hashes.add(last["b2_scan_project"]["output_sha256"])
            b3_hashes.add(last["b3_point_lookup"]["output_sha256"])
            docs_results.append(
                {
                    "engine": last["engine"],
                    "schema_mode": schema,
                    "sync_mode": sync,
                    "batch_size": last["batch_size"],
                    "b1_import_s": _median_summary([r["b1_import"]["elapsed_s"] for r in runs]),
                    "b1_docs_per_s_median": round(statistics.median([r["b1_import"]["docs_per_s"] for r in runs]), 1),
                    "b1_mb_per_s_median": round(statistics.median([r["b1_import"]["mb_per_s"] for r in runs]), 2),
                    "b2_scan_s": _median_summary([r["b2_scan_project"]["elapsed_s"] for r in runs]),
                    "b2_mb_per_s_median": round(statistics.median([r["b2_scan_project"]["mb_per_s"] for r in runs]), 2),
                    "b2_output_sha256": last["b2_scan_project"]["output_sha256"],
                    "b3_p50_us_median": round(statistics.median([r["b3_point_lookup"]["p50_us"] for r in runs]), 2),
                    "b3_p95_us_median": round(statistics.median([r["b3_point_lookup"]["p95_us"] for r in runs]), 2),
                    "b3_p99_us_median": round(statistics.median([r["b3_point_lookup"]["p99_us"] for r in runs]), 2),
                    "b3_output_sha256": last["b3_point_lookup"]["output_sha256"],
                    "b6_reopen_ms_median": round(statistics.median([r["b6_footprint"]["reopen_count_ms"] for r in runs]), 3),
                    "disk_bytes": last["b6_footprint"]["disk_bytes_final"],
                    "peak_rss_mib": last["b6_footprint"]["peak_rss_mib"],
                }
            )

        # 3) B4 History & Time-Travel workload
        for fmt in ("text", "jsonb"):
            for sync in ("OFF", "NORMAL", "FULL"):
                run_history_benchmark(
                    mutations_jsonl=hist_dir / "mutations.jsonl",
                    queries_json=hist_dir / "history_queries.json",
                    work_dir=work_dir,
                    storage_format=fmt,
                    sync_mode=sync,
                )
                runs = [
                    run_history_benchmark(
                        mutations_jsonl=hist_dir / "mutations.jsonl",
                        queries_json=hist_dir / "history_queries.json",
                        work_dir=work_dir,
                        storage_format=fmt,
                        sync_mode=sync,
                    )
                    for _ in range(iters)
                ]
                last = runs[-1]
                b4_hist_hashes.add(last["history_query"]["output_sha256"])
                b4_rev_hashes.add(last["get_at_rev_query"]["output_sha256"])
                hist_results.append(
                    {
                        "engine": last["engine"],
                        "sync_mode": sync,
                        "mutations": last["mutations"],
                        "write_elapsed_s": _median_summary([r["write_elapsed_s"] for r in runs]),
                        "mutations_per_s_median": round(statistics.median([r["mutations_per_s"] for r in runs]), 1),
                        "history_p50_us": round(statistics.median([r["history_query"]["p50_us"] for r in runs]), 2),
                        "history_p95_us": round(statistics.median([r["history_query"]["p95_us"] for r in runs]), 2),
                        "history_p99_us": round(statistics.median([r["history_query"]["p99_us"] for r in runs]), 2),
                        "get_rev_p50_us": round(statistics.median([r["get_at_rev_query"]["p50_us"] for r in runs]), 2),
                        "get_rev_p95_us": round(statistics.median([r["get_at_rev_query"]["p95_us"] for r in runs]), 2),
                        "get_rev_p99_us": round(statistics.median([r["get_at_rev_query"]["p99_us"] for r in runs]), 2),
                        "disk_bytes": last["disk_bytes"],
                        "peak_rss_mib": last["peak_rss_mib"],
                    }
                )

        # 4) B5 Batch scaling (1 / 100 / 1000 / 10000) for SQLite JSONB across OFF / NORMAL / FULL
        for sync in ("OFF", "NORMAL", "FULL"):
            for bs in (1, 100, 1000, 10000):
                if profile == "smoke":
                    limit_docs = 200 if (sync == "FULL" and bs == 1) else 1000
                else:
                    if bs == 1:
                        limit_docs = 200 if sync == "FULL" else 2000
                    else:
                        limit_docs = 10000
                runs = [
                    run_batch_scaling_benchmark(
                        docs_jsonl=docs_dir / "docs.jsonl",
                        work_dir=work_dir,
                        storage_format="jsonb",
                        sync_mode=sync,
                        batch_size=bs,
                        max_docs=limit_docs,
                    )
                    for _ in range(3)
                ]
                b5_results.append(
                    {
                        "engine": "sqlite_jsonb",
                        "sync_mode": sync,
                        "batch_size": bs,
                        "docs": runs[-1]["docs"],
                        "docs_per_s_median": round(statistics.median([r["docs_per_s"] for r in runs]), 1),
                        "ms_per_commit_median": round(statistics.median([r["ms_per_commit"] for r in runs]), 3),
                        "atomicity_note": runs[-1]["atomicity_note"],
                    }
                )

    # Cryptographic output parity assertions across all baselines!
    if len(b2_hashes) != 1:
        raise RuntimeError(f"B2 projection SHA-256 mismatch across engines: {b2_hashes}")
    if len(b3_hashes) != 1:
        raise RuntimeError(f"B3 point lookup SHA-256 mismatch across engines: {b3_hashes}")
    if len(b4_hist_hashes) != 1 or len(b4_rev_hashes) != 1:
        raise RuntimeError("B4 history/time-travel SHA-256 mismatch across engines")

    report = {
        "profile": profile,
        "seed": seed,
        "iterations": iters,
        "environment": env,
        "datasets": {"documents": docs_manifest, "history": hist_manifest},
        "parity_verified": {
            "b2_scan_project_sha256": next(iter(b2_hashes)),
            "b3_point_lookup_sha256": next(iter(b3_hashes)),
            "b4_history_sha256": next(iter(b4_hist_hashes)),
            "b4_get_rev_sha256": next(iter(b4_rev_hashes)),
        },
        "jsonl_reference": jsonl_summary,
        "documents_baselines": docs_results,
        "history_baselines": hist_results,
        "batch_scaling_b5": b5_results,
    }
    return report


def write_outputs(profile: str, report: dict[str, Any]) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    json_path = RESULTS_DIR / f"{profile}_latest.json"
    csv_path = RESULTS_DIR / f"{profile}_latest.csv"
    md_path = RESULTS_DIR / f"{profile}_summary.md"

    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    # Flat CSV of documents baselines
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "engine",
                "schema_mode",
                "sync_mode",
                "b1_median_s",
                "b1_docs_per_s",
                "b1_mb_per_s",
                "b2_median_s",
                "b3_p50_us",
                "b3_p95_us",
                "b3_p99_us",
                "b6_reopen_ms",
                "disk_bytes",
            ]
        )
        jr = report["jsonl_reference"]
        writer.writerow(
            [
                jr["engine"],
                jr["schema_mode"],
                jr["sync_mode"],
                jr["b1_import_s"]["median"],
                jr["b1_docs_per_s_median"],
                jr["b1_mb_per_s_median"],
                jr["b2_scan_s"]["median"],
                jr["b3_lookup_p50_us"],
                jr["b3_lookup_p95_us"],
                "",
                "",
                jr["disk_bytes"],
            ]
        )
        for r in report["documents_baselines"]:
            writer.writerow(
                [
                    r["engine"],
                    r["schema_mode"],
                    r["sync_mode"],
                    r["b1_import_s"]["median"],
                    r["b1_docs_per_s_median"],
                    r["b1_mb_per_s_median"],
                    r["b2_scan_s"]["median"],
                    r["b3_p50_us_median"],
                    r["b3_p95_us_median"],
                    r["b3_p99_us_median"],
                    r["b6_reopen_ms_median"],
                    r["disk_bytes"],
                ]
            )

    env = report["environment"]
    doc_m = report["datasets"]["documents"]
    hist_m = report["datasets"]["history"]
    lines = [
        f"# Baseline Benchmark Summary (`{profile}`)",
        "",
        f"- **Timestamp (UTC):** {env['timestamp_utc']}",
        f"- **Hardware / OS:** {env['cpu']}, {env['ram_gib']} GiB RAM, {env['os']}",
        f"- **Toolchain:** Python {env['python_version']}, SQLite {env['sqlite_version']} (WAL + native JSONB)",
        f"- **Iterations:** {report['iterations']} timed runs after warmup (`{env['cache_state']}`)",
        f"- **Documents dataset:** `{doc_m['profile']}` ({doc_m['num_docs']:,} docs, {doc_m['files']['docs.jsonl']['bytes'] / (1024*1024):.2f} MiB, SHA-256 `{doc_m['files']['docs.jsonl']['sha256'][:12]}...`)",
        f"- **History dataset:** `{hist_m['profile']}` ({hist_m['total_ops']:,} ops = {hist_m['unique_ids']:,} IDs × {hist_m['versions_per_id']} versions, {hist_m['tombstones']:,} tombstones)",
        f"- **Output Hash Parity:** VERIFIED across all engines (`B2={report['parity_verified']['b2_scan_project_sha256'][:12]}`, `B3={report['parity_verified']['b3_point_lookup_sha256'][:12]}`)",
        "",
        "## B1 / B2 / B3 / B6 — Documents Workload",
        "",
        "| Engine | Schema | Sync | B1 Import (s) | B1 docs/s | B1 MB/s | B2 Scan (s) | B3 p50 (µs) | B3 p95 (µs) | B6 Reopen (ms) | Disk (MiB) |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    jr = report["jsonl_reference"]
    lines.append(
        f"| `{jr['engine']}` | unindexed | OS_BUFFERED | {jr['b1_import_s']['median']} | {jr['b1_docs_per_s_median']:,.1f} | {jr['b1_mb_per_s_median']} | {jr['b2_scan_s']['median']} | {jr['b3_lookup_p50_us']:,.1f} | {jr['b3_lookup_p95_us']:,.1f} | — | {jr['disk_bytes'] / (1024*1024):.2f} |"
    )
    for r in report["documents_baselines"]:
        lines.append(
            f"| `{r['engine']}` | {r['schema_mode']} | {r['sync_mode']} | {r['b1_import_s']['median']} | {r['b1_docs_per_s_median']:,.1f} | {r['b1_mb_per_s_median']} | {r['b2_scan_s']['median']} | {r['b3_p50_us_median']} | {r['b3_p95_us_median']} | {r['b6_reopen_ms_median']} | {r['disk_bytes'] / (1024*1024):.2f} |"
        )

    lines.extend(
        [
            "",
            "## B4 — Versioned History & Time-Travel Workload",
            "",
            "| Engine | Sync | Write (s) | Mutations/s | `history(id)` p50 / p95 (µs) | `get(id, rev)` p50 / p95 (µs) | Disk (MiB) |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for r in report["history_baselines"]:
        lines.append(
            f"| `{r['engine']}` | {r['sync_mode']} | {r['write_elapsed_s']['median']} | {r['mutations_per_s_median']:,.1f} | {r['history_p50_us']} / {r['history_p95_us']} | {r['get_rev_p50_us']} / {r['get_rev_p95_us']} | {r['disk_bytes'] / (1024*1024):.2f} |"
        )

    lines.extend(
        [
            "",
            "## B5 — Batch Commit Scaling (`sqlite_jsonb`, versioned schema)",
            "",
            "| Sync | Batch Size | Docs | Throughput (docs/s) | ms / commit |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for r in report["batch_scaling_b5"]:
        lines.append(
            f"| {r['sync_mode']} | {r['batch_size']} | {r['docs']} | {r['docs_per_s_median']:,.1f} | {r['ms_per_commit_median']} |"
        )

    lines.extend(
        [
            "",
            "### Methodological Caveats",
            "- BloodDB itself is **not** included above (Blood compiler not yet released as of 2026-12-13).",
            "- SQLite `FULL` invokes `F_FULLFSYNC` on macOS APFS; `batch_size=1` under `FULL` reflects genuine per-commit physical barrier latency.",
            "- JSONL unindexed B3 latency reflects O(N) linear scan and demonstrates index architecture value, not language runtime speed.",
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
