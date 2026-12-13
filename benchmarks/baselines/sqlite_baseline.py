#!/usr/bin/env python3
"""Honest, tuned SQLite (TEXT & JSONB) baseline for BloodDB benchmarks.

Implements three schemas:
- current_only: non-versioned table (docs_current)
- history_only: compact single-table versioned store (doc_history + idx(id, rev))
- dual_table: materialized current state + doc_history

Implements four explicit durability modes and reads back actual PRAGMA values:
- OFF            (synchronous=OFF, fullfsync=OFF)
- NORMAL         (WAL, synchronous=NORMAL, fullfsync=OFF)
- FULL           (WAL, synchronous=FULL, fullfsync=OFF)
- FULL_FULLFSYNC (WAL, synchronous=FULL, fullfsync=ON -> true macOS F_FULLFSYNC)

Supports --worker CLI mode so run_baselines.py executes each configuration in
an isolated child process for accurate per-engine peak RSS measurements.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import resource
import sqlite3
import statistics
import sys
import tempfile
import time
from typing import Any


def peak_rss_mib() -> float:
    """Return process peak RSS in MiB (macOS reports bytes, Linux reports KiB)."""
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return rss / (1024.0 * 1024.0)
    return rss / 1024.0


def total_db_bytes(db_path: Path) -> int:
    """Sum main DB file + WAL + SHM sidecar files."""
    total = 0
    for suffix in ("", "-wal", "-shm"):
        p = Path(f"{db_path}{suffix}")
        if p.exists():
            total += p.stat().st_size
    return total


def _percentiles_us(samples_us: list[float]) -> dict[str, float]:
    s = sorted(samples_us)
    n = len(s)
    return {
        "count": n,
        "p50_us": round(s[n // 2], 2),
        "p95_us": round(s[min(n - 1, int(n * 0.95))], 2),
        "p99_us": round(s[min(n - 1, int(n * 0.99))], 2),
        "min_us": round(s[0], 2),
        "max_us": round(s[-1], 2),
    }


def _open_conn(db_path: Path, sync_mode: str) -> tuple[sqlite3.Connection, dict[str, Any]]:
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    conn.execute("PRAGMA journal_mode = WAL;")
    if sync_mode == "FULL_FULLFSYNC":
        conn.execute("PRAGMA synchronous = FULL;")
        conn.execute("PRAGMA fullfsync = ON;")
    else:
        conn.execute(f"PRAGMA synchronous = {sync_mode};")
        conn.execute("PRAGMA fullfsync = OFF;")
    pragmas = {
        "journal_mode": conn.execute("PRAGMA journal_mode;").fetchone()[0],
        "synchronous": conn.execute("PRAGMA synchronous;").fetchone()[0],
        "fullfsync": conn.execute("PRAGMA fullfsync;").fetchone()[0],
        "checkpoint_fullfsync": conn.execute("PRAGMA checkpoint_fullfsync;").fetchone()[0],
    }
    return conn, pragmas


def _canonical_doc(raw_json_str: str) -> str:
    return json.dumps(
        json.loads(raw_json_str),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def run_documents_benchmark(
    *,
    docs_jsonl: Path,
    lookups_json: Path,
    work_dir: Path,
    storage_format: str,  # "text" | "jsonb"
    schema_mode: str,     # "current_only" | "history_only" | "dual_table"
    sync_mode: str,       # "OFF" | "NORMAL" | "FULL" | "FULL_FULLFSYNC"
    batch_size: int = 1000,
) -> dict[str, Any]:
    assert storage_format in ("text", "jsonb")
    assert schema_mode in ("current_only", "history_only", "dual_table")
    assert sync_mode in ("OFF", "NORMAL", "FULL", "FULL_FULLFSYNC")

    db_path = work_dir / f"docs_{storage_format}_{schema_mode}_{sync_mode}.sqlite"
    for suffix in ("", "-wal", "-shm"):
        p = Path(f"{db_path}{suffix}")
        if p.exists():
            p.unlink()

    raw_bytes = docs_jsonl.stat().st_size
    lookup_ids: list[str] = json.loads(lookups_json.read_text(encoding="utf-8"))

    conn, pragmas = _open_conn(db_path, sync_mode)
    col_type = "TEXT" if storage_format == "text" else "BLOB"

    if schema_mode == "current_only":
        conn.execute(
            f"CREATE TABLE docs_current (id TEXT PRIMARY KEY, rev INTEGER NOT NULL, doc {col_type} NOT NULL) WITHOUT ROWID;"
        )
    elif schema_mode == "history_only":
        conn.execute(
            f"CREATE TABLE doc_history (rev INTEGER PRIMARY KEY, id TEXT NOT NULL, deleted INTEGER NOT NULL, doc {col_type});"
        )
        conn.execute("CREATE INDEX idx_doc_history_id_rev ON doc_history (id, rev);")
    else:  # dual_table
        conn.execute(
            f"CREATE TABLE docs_current (id TEXT PRIMARY KEY, latest_rev INTEGER NOT NULL, deleted INTEGER NOT NULL, doc {col_type}) WITHOUT ROWID;"
        )
        conn.execute(
            f"CREATE TABLE doc_history (rev INTEGER PRIMARY KEY, id TEXT NOT NULL, deleted INTEGER NOT NULL, doc {col_type});"
        )
        conn.execute("CREATE INDEX idx_doc_history_id_rev ON doc_history (id, rev);")

    val_expr = "?" if storage_format == "text" else "jsonb(?)"
    insert_cur_sql = (
        f"INSERT OR REPLACE INTO docs_current (id, rev, doc) VALUES (?, ?, {val_expr})"
        if schema_mode == "current_only"
        else f"INSERT OR REPLACE INTO docs_current (id, latest_rev, deleted, doc) VALUES (?, ?, 0, {val_expr})"
    )
    insert_hist_sql = (
        f"INSERT INTO doc_history (rev, id, deleted, doc) VALUES (?, ?, 0, {val_expr})"
    )

    # B1: Bulk JSONL Import with JSON validation
    t0 = time.perf_counter()
    count = 0
    rev = 0
    in_tx = False
    cur = conn.cursor()
    with docs_jsonl.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\r\n")
            if not line:
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict) or not isinstance(obj.get("id"), str):
                raise ValueError("Invalid JSONL line in benchmark fixture")
            doc_id = obj["id"]
            rev += 1
            if not in_tx:
                cur.execute("BEGIN")
                in_tx = True
            if schema_mode == "current_only":
                cur.execute(insert_cur_sql, (doc_id, rev, line))
            elif schema_mode == "history_only":
                cur.execute(insert_hist_sql, (rev, doc_id, line))
            else:
                cur.execute(insert_cur_sql, (doc_id, rev, line))
                cur.execute(insert_hist_sql, (rev, doc_id, line))
            count += 1
            if count % batch_size == 0:
                cur.execute("COMMIT")
                in_tx = False
    if in_tx:
        cur.execute("COMMIT")
    b1_elapsed = time.perf_counter() - t0
    disk_bytes_active = total_db_bytes(db_path)

    # B6: Close, record post-close disk footprint, and measure PURE open time separately from COUNT(*)
    conn.close()
    disk_bytes_closed = total_db_bytes(db_path)

    t_open = time.perf_counter()
    conn, _ = _open_conn(db_path, sync_mode)
    conn.execute("PRAGMA schema_version;").fetchone()
    b6_pure_open_ms = (time.perf_counter() - t_open) * 1000.0

    # B2: Sequential scan + field projection (id, status, score) sorted by id + SHA-256
    t_b2 = time.perf_counter()
    proj_hasher = hashlib.sha256()
    if schema_mode in ("current_only", "dual_table"):
        rows = conn.execute(
            "SELECT id, json_extract(doc, '$.status'), json_extract(doc, '$.score') "
            "FROM docs_current ORDER BY id"
        )
    else:
        # In standard_100k each ID appears once; general history_only query selects latest rev per id
        rows = conn.execute(
            "SELECT h.id, json_extract(h.doc, '$.status'), json_extract(h.doc, '$.score') "
            "FROM doc_history h "
            "JOIN (SELECT id, MAX(rev) AS max_rev FROM doc_history GROUP BY id) m "
            "  ON h.id = m.id AND h.rev = m.max_rev "
            "WHERE h.deleted = 0 ORDER BY h.id"
        )
    scanned = 0
    for doc_id, status, score in rows:
        out_line = f'{{"id":{json.dumps(doc_id)},"score":{score},"status":{json.dumps(status)}}}\n'
        proj_hasher.update(out_line.encode("utf-8"))
        scanned += 1
    b2_elapsed = time.perf_counter() - t_b2
    b2_hash = proj_hasher.hexdigest()
    assert scanned == count

    # B3: Random point lookups (1,000 queries)
    read_expr = "doc" if storage_format == "text" else "json(doc)"
    if schema_mode == "current_only":
        get_sql = f"SELECT rev, {read_expr} FROM docs_current WHERE id = ?"
    elif schema_mode == "dual_table":
        get_sql = f"SELECT latest_rev, {read_expr} FROM docs_current WHERE id = ? AND deleted = 0"
    else:
        get_sql = (
            f"SELECT rev, deleted, {read_expr} FROM doc_history "
            f"WHERE id = ? ORDER BY rev DESC LIMIT 1"
        )

    b3_lat_us: list[float] = []
    b3_hasher = hashlib.sha256()
    found = 0
    for qid in lookup_ids:
        tq0 = time.perf_counter()
        row = conn.execute(get_sql, (qid,)).fetchone()
        b3_lat_us.append((time.perf_counter() - tq0) * 1e6)
        if schema_mode == "history_only":
            if row is not None and row[1] == 0:
                found += 1
                b3_hasher.update(f"{qid}:{row[0]}:{_canonical_doc(row[2])}\n".encode("utf-8"))
            else:
                b3_hasher.update(f"{qid}:NONE\n".encode("utf-8"))
        else:
            if row is not None:
                found += 1
                b3_hasher.update(f"{qid}:{row[0]}:{_canonical_doc(row[1])}\n".encode("utf-8"))
            else:
                b3_hasher.update(f"{qid}:NONE\n".encode("utf-8"))

    conn.close()
    disk_bytes_final = total_db_bytes(db_path)

    return {
        "engine": f"sqlite_{storage_format}",
        "sqlite_version": sqlite3.sqlite_version,
        "schema_mode": schema_mode,
        "sync_mode": sync_mode,
        "pragmas": pragmas,
        "batch_size": batch_size,
        "b1_import": {
            "docs": count,
            "input_bytes": raw_bytes,
            "elapsed_s": round(b1_elapsed, 4),
            "docs_per_s": round(count / b1_elapsed, 1),
            "mb_per_s": round((raw_bytes / (1024 * 1024)) / b1_elapsed, 2),
        },
        "b2_scan_project": {
            "docs": scanned,
            "elapsed_s": round(b2_elapsed, 4),
            "mb_per_s": round((raw_bytes / (1024 * 1024)) / b2_elapsed, 2),
            "output_sha256": b2_hash,
        },
        "b3_point_lookup": {
            **_percentiles_us(b3_lat_us),
            "found": found,
            "output_sha256": b3_hasher.hexdigest(),
        },
        "b6_footprint": {
            "pure_open_ms": round(b6_pure_open_ms, 3),
            "disk_bytes_active": disk_bytes_active,
            "disk_bytes_closed": disk_bytes_closed,
            "disk_bytes_final": disk_bytes_final,
            "peak_rss_mib": round(peak_rss_mib(), 2),
        },
    }


def run_history_benchmark(
    *,
    mutations_jsonl: Path,
    queries_json: Path,
    work_dir: Path,
    storage_format: str,
    schema_mode: str,   # "history_only" | "dual_table"
    sync_mode: str,     # "OFF" | "NORMAL" | "FULL" | "FULL_FULLFSYNC"
    batch_size: int = 1000,
) -> dict[str, Any]:
    assert schema_mode in ("history_only", "dual_table")
    db_path = work_dir / f"hist_{storage_format}_{schema_mode}_{sync_mode}.sqlite"
    for suffix in ("", "-wal", "-shm"):
        p = Path(f"{db_path}{suffix}")
        if p.exists():
            p.unlink()

    queries = json.loads(queries_json.read_text(encoding="utf-8"))
    history_ids: list[str] = queries["history_ids"]
    rev_queries: list[dict[str, Any]] = queries["rev_queries"]

    conn, pragmas = _open_conn(db_path, sync_mode)
    col_type = "TEXT" if storage_format == "text" else "BLOB"
    if schema_mode == "dual_table":
        conn.execute(
            f"CREATE TABLE docs_current (id TEXT PRIMARY KEY, latest_rev INTEGER NOT NULL, deleted INTEGER NOT NULL, doc {col_type}) WITHOUT ROWID;"
        )
    conn.execute(
        f"CREATE TABLE doc_history (rev INTEGER PRIMARY KEY, id TEXT NOT NULL, deleted INTEGER NOT NULL, doc {col_type});"
    )
    conn.execute("CREATE INDEX idx_doc_history_id_rev ON doc_history (id, rev);")

    val_expr = "?" if storage_format == "text" else "jsonb(?)"
    put_cur_sql = f"INSERT OR REPLACE INTO docs_current (id, latest_rev, deleted, doc) VALUES (?, ?, 0, {val_expr})"
    put_hist_sql = f"INSERT INTO doc_history (rev, id, deleted, doc) VALUES (?, ?, 0, {val_expr})"
    del_cur_sql = "INSERT OR REPLACE INTO docs_current (id, latest_rev, deleted, doc) VALUES (?, ?, 1, NULL)"
    del_hist_sql = "INSERT INTO doc_history (rev, id, deleted, doc) VALUES (?, ?, 1, NULL)"

    t0 = time.perf_counter()
    rev = 0
    in_tx = False
    cur = conn.cursor()
    with mutations_jsonl.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\r\n")
            if not line:
                continue
            entry = json.loads(line)
            op = entry["op"]
            doc_id = entry["id"]
            rev += 1
            if not in_tx:
                cur.execute("BEGIN")
                in_tx = True
            if op == "put":
                doc_str = json.dumps(entry["doc"], separators=(",", ":"), ensure_ascii=False)
                if schema_mode == "dual_table":
                    cur.execute(put_cur_sql, (doc_id, rev, doc_str))
                cur.execute(put_hist_sql, (rev, doc_id, doc_str))
            else:
                if schema_mode == "dual_table":
                    cur.execute(del_cur_sql, (doc_id, rev))
                cur.execute(del_hist_sql, (rev, doc_id))
            if rev % batch_size == 0:
                cur.execute("COMMIT")
                in_tx = False
    if in_tx:
        cur.execute("COMMIT")
    write_elapsed = time.perf_counter() - t0
    disk_bytes_active = total_db_bytes(db_path)

    read_expr = (
        "CASE WHEN deleted = 0 THEN doc ELSE NULL END"
        if storage_format == "text"
        else "CASE WHEN deleted = 0 THEN json(doc) ELSE NULL END"
    )
    hist_sql = f"SELECT rev, deleted, {read_expr} FROM doc_history WHERE id = ? ORDER BY rev ASC"
    get_rev_sql = (
        f"SELECT rev, deleted, {read_expr} FROM doc_history "
        f"WHERE id = ? AND rev <= ? ORDER BY rev DESC LIMIT 1"
    )

    # Full canonical content hashing for history(id) and get(id, rev) parity!
    hist_lat_us: list[float] = []
    hist_hasher = hashlib.sha256()
    for qid in history_ids:
        tq0 = time.perf_counter()
        rows = conn.execute(hist_sql, (qid,)).fetchall()
        hist_lat_us.append((time.perf_counter() - tq0) * 1e6)
        hist_hasher.update(f"ID:{qid}\n".encode("utf-8"))
        for r_rev, r_del, r_doc in rows:
            body = "DEL" if r_del else _canonical_doc(r_doc)
            hist_hasher.update(f"{r_rev}:{r_del}:{body}\n".encode("utf-8"))

    rev_lat_us: list[float] = []
    rev_hasher = hashlib.sha256()
    live_hits = 0
    for q in rev_queries:
        qid, target_rev = q["id"], q["rev"]
        tq0 = time.perf_counter()
        row = conn.execute(get_rev_sql, (qid, target_rev)).fetchone()
        rev_lat_us.append((time.perf_counter() - tq0) * 1e6)
        if row is not None and row[1] == 0:
            live_hits += 1
            rev_hasher.update(
                f"{qid}@{target_rev}->{row[0]}:{_canonical_doc(row[2])}\n".encode("utf-8")
            )
        else:
            rev_hasher.update(f"{qid}@{target_rev}->NONE\n".encode("utf-8"))

    conn.close()
    disk_bytes_closed = total_db_bytes(db_path)

    return {
        "engine": f"sqlite_{storage_format}",
        "schema_mode": schema_mode,
        "sync_mode": sync_mode,
        "pragmas": pragmas,
        "batch_size": batch_size,
        "mutations": rev,
        "input_bytes": mutations_jsonl.stat().st_size,
        "write_elapsed_s": round(write_elapsed, 4),
        "mutations_per_s": round(rev / write_elapsed, 1),
        "history_query": {
            **_percentiles_us(hist_lat_us),
            "output_sha256": hist_hasher.hexdigest(),
        },
        "get_at_rev_query": {
            **_percentiles_us(rev_lat_us),
            "live_hits": live_hits,
            "output_sha256": rev_hasher.hexdigest(),
        },
        "disk_bytes_active": disk_bytes_active,
        "disk_bytes_closed": disk_bytes_closed,
        "peak_rss_mib": round(peak_rss_mib(), 2),
    }


def run_batch_scaling_benchmark(
    *,
    docs_jsonl: Path,
    work_dir: Path,
    storage_format: str,
    schema_mode: str,
    sync_mode: str,
    batch_size: int,
    max_docs: int = 2000,
) -> dict[str, Any]:
    db_path = work_dir / f"b5_{storage_format}_{schema_mode}_{sync_mode}_b{batch_size}.sqlite"
    for suffix in ("", "-wal", "-shm"):
        p = Path(f"{db_path}{suffix}")
        if p.exists():
            p.unlink()

    lines: list[tuple[str, str]] = []
    with docs_jsonl.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\r\n")
            if not line:
                continue
            obj = json.loads(line)
            lines.append((obj["id"], line))
            if len(lines) >= max_docs:
                break

    conn, pragmas = _open_conn(db_path, sync_mode)
    col_type = "TEXT" if storage_format == "text" else "BLOB"
    if schema_mode == "dual_table":
        conn.execute(
            f"CREATE TABLE docs_current (id TEXT PRIMARY KEY, latest_rev INTEGER NOT NULL, deleted INTEGER NOT NULL, doc {col_type}) WITHOUT ROWID;"
        )
    conn.execute(
        f"CREATE TABLE doc_history (rev INTEGER PRIMARY KEY, id TEXT NOT NULL, deleted INTEGER NOT NULL, doc {col_type});"
    )
    conn.execute("CREATE INDEX idx_doc_history_id_rev ON doc_history (id, rev);")

    val_expr = "?" if storage_format == "text" else "jsonb(?)"
    put_cur = f"INSERT OR REPLACE INTO docs_current (id, latest_rev, deleted, doc) VALUES (?, ?, 0, {val_expr})"
    put_hist = f"INSERT INTO doc_history (rev, id, deleted, doc) VALUES (?, ?, 0, {val_expr})"

    t0 = time.perf_counter()
    cur = conn.cursor()
    for i in range(0, len(lines), batch_size):
        chunk = lines[i : i + batch_size]
        cur.execute("BEGIN")
        for offset, (doc_id, raw) in enumerate(chunk, start=i + 1):
            if schema_mode == "dual_table":
                cur.execute(put_cur, (doc_id, offset, raw))
            cur.execute(put_hist, (offset, doc_id, raw))
        cur.execute("COMMIT")
    elapsed = time.perf_counter() - t0
    disk_bytes_active = total_db_bytes(db_path)
    conn.close()
    disk_bytes_closed = total_db_bytes(db_path)

    return {
        "engine": f"sqlite_{storage_format}",
        "schema_mode": schema_mode,
        "sync_mode": sync_mode,
        "pragmas": pragmas,
        "batch_size": batch_size,
        "docs": len(lines),
        "elapsed_s": round(elapsed, 4),
        "docs_per_s": round(len(lines) / elapsed, 1),
        "ms_per_commit": round(
            (elapsed * 1000.0) / max(1, (len(lines) + batch_size - 1) // batch_size), 3
        ),
        "disk_bytes_active": disk_bytes_active,
        "disk_bytes_closed": disk_bytes_closed,
        "peak_rss_mib": round(peak_rss_mib(), 2),
        "atomicity_note": "multi-record SQLite transaction (not equivalent to P0 single-record commit when batch_size > 1)",
    }


def _median_summary(runs: list[float]) -> dict[str, float]:
    s = sorted(runs)
    return {
        "median": round(statistics.median(s), 4),
        "min": round(s[0], 4),
        "max": round(s[-1], 4),
        "runs": len(s),
    }


def main() -> int:
    """Isolated child-process worker entrypoint for accurate per-engine peak RSS."""
    parser = argparse.ArgumentParser(description="Isolated SQLite benchmark worker")
    parser.add_argument("--mode", choices=["docs", "history", "b5"], required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--queries", type=Path)
    parser.add_argument("--format", choices=["text", "jsonb"], required=True)
    parser.add_argument("--schema", choices=["current_only", "history_only", "dual_table"], required=True)
    parser.add_argument("--sync", choices=["OFF", "NORMAL", "FULL", "FULL_FULLFSYNC"], required=True)
    parser.add_argument("--iters", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--max-docs", type=int, default=2000)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="blooddb_worker_") as td:
        wd = Path(td)
        if args.mode == "docs":
            assert args.queries is not None
            # Warmup
            run_documents_benchmark(
                docs_jsonl=args.input,
                lookups_json=args.queries,
                work_dir=wd,
                storage_format=args.format,
                schema_mode=args.schema,
                sync_mode=args.sync,
                batch_size=args.batch_size,
            )
            runs = [
                run_documents_benchmark(
                    docs_jsonl=args.input,
                    lookups_json=args.queries,
                    work_dir=wd,
                    storage_format=args.format,
                    schema_mode=args.schema,
                    sync_mode=args.sync,
                    batch_size=args.batch_size,
                )
                for _ in range(args.iters)
            ]
            last = runs[-1]
            out = {
                "engine": last["engine"],
                "schema_mode": args.schema,
                "sync_mode": args.sync,
                "pragmas": last["pragmas"],
                "batch_size": args.batch_size,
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
                "b6_pure_open_ms_median": round(statistics.median([r["b6_footprint"]["pure_open_ms"] for r in runs]), 3),
                "disk_bytes_active": last["b6_footprint"]["disk_bytes_active"],
                "disk_bytes_closed": last["b6_footprint"]["disk_bytes_closed"],
                "peak_rss_mib": round(peak_rss_mib(), 2),
            }
        elif args.mode == "history":
            assert args.queries is not None
            run_history_benchmark(
                mutations_jsonl=args.input,
                queries_json=args.queries,
                work_dir=wd,
                storage_format=args.format,
                schema_mode=args.schema,
                sync_mode=args.sync,
                batch_size=args.batch_size,
            )
            runs = [
                run_history_benchmark(
                    mutations_jsonl=args.input,
                    queries_json=args.queries,
                    work_dir=wd,
                    storage_format=args.format,
                    schema_mode=args.schema,
                    sync_mode=args.sync,
                    batch_size=args.batch_size,
                )
                for _ in range(args.iters)
            ]
            last = runs[-1]
            out = {
                "engine": last["engine"],
                "schema_mode": args.schema,
                "sync_mode": args.sync,
                "pragmas": last["pragmas"],
                "mutations": last["mutations"],
                "write_elapsed_s": _median_summary([r["write_elapsed_s"] for r in runs]),
                "mutations_per_s_median": round(statistics.median([r["mutations_per_s"] for r in runs]), 1),
                "history_p50_us": round(statistics.median([r["history_query"]["p50_us"] for r in runs]), 2),
                "history_p95_us": round(statistics.median([r["history_query"]["p95_us"] for r in runs]), 2),
                "history_p99_us": round(statistics.median([r["history_query"]["p99_us"] for r in runs]), 2),
                "history_output_sha256": last["history_query"]["output_sha256"],
                "get_rev_p50_us": round(statistics.median([r["get_at_rev_query"]["p50_us"] for r in runs]), 2),
                "get_rev_p95_us": round(statistics.median([r["get_at_rev_query"]["p95_us"] for r in runs]), 2),
                "get_rev_p99_us": round(statistics.median([r["get_at_rev_query"]["p99_us"] for r in runs]), 2),
                "get_rev_output_sha256": last["get_at_rev_query"]["output_sha256"],
                "disk_bytes_active": last["disk_bytes_active"],
                "disk_bytes_closed": last["disk_bytes_closed"],
                "peak_rss_mib": round(peak_rss_mib(), 2),
            }
        else:  # b5 with dedicated warmup
            run_batch_scaling_benchmark(
                docs_jsonl=args.input,
                work_dir=wd,
                storage_format=args.format,
                schema_mode=args.schema,
                sync_mode=args.sync,
                batch_size=args.batch_size,
                max_docs=args.max_docs,
            )
            runs = [
                run_batch_scaling_benchmark(
                    docs_jsonl=args.input,
                    work_dir=wd,
                    storage_format=args.format,
                    schema_mode=args.schema,
                    sync_mode=args.sync,
                    batch_size=args.batch_size,
                    max_docs=args.max_docs,
                )
                for _ in range(args.iters)
            ]
            last = runs[-1]
            out = {
                "engine": last["engine"],
                "schema_mode": args.schema,
                "sync_mode": args.sync,
                "pragmas": last["pragmas"],
                "batch_size": args.batch_size,
                "docs": last["docs"],
                "docs_per_s_median": round(statistics.median([r["docs_per_s"] for r in runs]), 1),
                "ms_per_commit_median": round(statistics.median([r["ms_per_commit"] for r in runs]), 3),
                "peak_rss_mib": round(peak_rss_mib(), 2),
                "atomicity_note": last["atomicity_note"],
            }
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
