"""Honest, tuned SQLite (TEXT & JSONB) baseline for BloodDB benchmarks.

Implements both current-state-only and full-versioned-history schemas using
WAL mode, prepared statements, explicit durability modes (OFF / NORMAL / FULL),
and canonical output SHA-256 verification.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import resource
import sqlite3
import sys
import time
from typing import Any


def peak_rss_mib() -> float:
    """Return process peak RSS in MiB (handles macOS bytes vs Linux KiB)."""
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


def _open_conn(db_path: Path, sync_mode: str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute(f"PRAGMA synchronous = {sync_mode};")
    return conn


def run_documents_benchmark(
    *,
    docs_jsonl: Path,
    lookups_json: Path,
    work_dir: Path,
    storage_format: str,  # "text" | "jsonb"
    schema_mode: str,     # "current_only" | "versioned"
    sync_mode: str,       # "OFF" | "NORMAL" | "FULL"
    batch_size: int = 1000,
) -> dict[str, Any]:
    """Run B1 (import), B2 (scan+project), B3 (point lookup), B6 (reopen+footprint)."""
    assert storage_format in ("text", "jsonb")
    assert schema_mode in ("current_only", "versioned")
    assert sync_mode in ("OFF", "NORMAL", "FULL")

    db_path = work_dir / f"docs_{storage_format}_{schema_mode}_{sync_mode}.sqlite"
    for suffix in ("", "-wal", "-shm"):
        p = Path(f"{db_path}{suffix}")
        if p.exists():
            p.unlink()

    raw_bytes = docs_jsonl.stat().st_size
    lookup_ids: list[str] = json.loads(lookups_json.read_text(encoding="utf-8"))

    conn = _open_conn(db_path, sync_mode)
    col_type = "TEXT" if storage_format == "text" else "BLOB"

    if schema_mode == "current_only":
        conn.execute(
            f"""
            CREATE TABLE docs_current (
                id TEXT PRIMARY KEY,
                rev INTEGER NOT NULL,
                doc {col_type} NOT NULL
            ) WITHOUT ROWID;
            """
        )
    else:
        conn.execute(
            f"""
            CREATE TABLE docs_current (
                id TEXT PRIMARY KEY,
                latest_rev INTEGER NOT NULL,
                deleted INTEGER NOT NULL,
                doc {col_type}
            ) WITHOUT ROWID;
            """
        )
        conn.execute(
            f"""
            CREATE TABLE doc_history (
                rev INTEGER PRIMARY KEY,
                id TEXT NOT NULL,
                deleted INTEGER NOT NULL,
                doc {col_type}
            );
            """
        )
        conn.execute("CREATE INDEX idx_doc_history_id_rev ON doc_history (id, rev);")

    val_expr = "?" if storage_format == "text" else "jsonb(?)"
    if schema_mode == "current_only":
        insert_cur_sql = (
            f"INSERT OR REPLACE INTO docs_current (id, rev, doc) VALUES (?, ?, {val_expr})"
        )
    else:
        insert_cur_sql = (
            f"INSERT OR REPLACE INTO docs_current (id, latest_rev, deleted, doc) "
            f"VALUES (?, ?, 0, {val_expr})"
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
            line = line.strip()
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
    disk_bytes_post_import = total_db_bytes(db_path)

    # B6: Close and reopen + count check
    conn.close()
    t_open = time.perf_counter()
    conn = _open_conn(db_path, sync_mode)
    live_count = conn.execute("SELECT COUNT(*) FROM docs_current").fetchone()[0]
    b6_open_ms = (time.perf_counter() - t_open) * 1000.0
    assert live_count == count

    # B2: Sequential scan + field projection (id, status, score) sorted by id + SHA-256
    t_b2 = time.perf_counter()
    proj_hasher = hashlib.sha256()
    if storage_format == "text":
        rows = conn.execute(
            "SELECT id, json_extract(doc, '$.status'), json_extract(doc, '$.score') "
            "FROM docs_current ORDER BY id"
        )
    else:
        rows = conn.execute(
            "SELECT id, json_extract(doc, '$.status'), json_extract(doc, '$.score') "
            "FROM docs_current ORDER BY id"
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
    else:
        get_sql = f"SELECT latest_rev, {read_expr} FROM docs_current WHERE id = ? AND deleted = 0"

    b3_lat_us: list[float] = []
    b3_hasher = hashlib.sha256()
    found = 0
    for qid in lookup_ids:
        tq0 = time.perf_counter()
        row = conn.execute(get_sql, (qid,)).fetchone()
        b3_lat_us.append((time.perf_counter() - tq0) * 1e6)
        if row is not None:
            found += 1
            parsed = json.loads(row[1])
            canon = json.dumps(parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            b3_hasher.update(f"{qid}:{row[0]}:{canon}\n".encode("utf-8"))
        else:
            b3_hasher.update(f"{qid}:NONE\n".encode("utf-8"))

    conn.close()
    disk_bytes_final = total_db_bytes(db_path)

    return {
        "engine": f"sqlite_{storage_format}",
        "sqlite_version": sqlite3.sqlite_version,
        "schema_mode": schema_mode,
        "sync_mode": sync_mode,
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
            "reopen_count_ms": round(b6_open_ms, 3),
            "disk_bytes_post_import": disk_bytes_post_import,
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
    sync_mode: str,
    batch_size: int = 1000,
) -> dict[str, Any]:
    """Run B4: versioned mutation stream, history(id), and historical get(id, rev)."""
    db_path = work_dir / f"hist_{storage_format}_{sync_mode}.sqlite"
    for suffix in ("", "-wal", "-shm"):
        p = Path(f"{db_path}{suffix}")
        if p.exists():
            p.unlink()

    queries = json.loads(queries_json.read_text(encoding="utf-8"))
    history_ids: list[str] = queries["history_ids"]
    rev_queries: list[dict[str, Any]] = queries["rev_queries"]

    conn = _open_conn(db_path, sync_mode)
    col_type = "TEXT" if storage_format == "text" else "BLOB"
    conn.execute(
        f"""
        CREATE TABLE docs_current (
            id TEXT PRIMARY KEY,
            latest_rev INTEGER NOT NULL,
            deleted INTEGER NOT NULL,
            doc {col_type}
        ) WITHOUT ROWID;
        """
    )
    conn.execute(
        f"""
        CREATE TABLE doc_history (
            rev INTEGER PRIMARY KEY,
            id TEXT NOT NULL,
            deleted INTEGER NOT NULL,
            doc {col_type}
        );
        """
    )
    conn.execute("CREATE INDEX idx_doc_history_id_rev ON doc_history (id, rev);")

    val_expr = "?" if storage_format == "text" else "jsonb(?)"
    put_cur_sql = (
        f"INSERT OR REPLACE INTO docs_current (id, latest_rev, deleted, doc) "
        f"VALUES (?, ?, 0, {val_expr})"
    )
    put_hist_sql = (
        f"INSERT INTO doc_history (rev, id, deleted, doc) VALUES (?, ?, 0, {val_expr})"
    )
    del_cur_sql = (
        "INSERT OR REPLACE INTO docs_current (id, latest_rev, deleted, doc) "
        "VALUES (?, ?, 1, NULL)"
    )
    del_hist_sql = (
        "INSERT INTO doc_history (rev, id, deleted, doc) VALUES (?, ?, 1, NULL)"
    )

    t0 = time.perf_counter()
    rev = 0
    in_tx = False
    cur = conn.cursor()
    with mutations_jsonl.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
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
                cur.execute(put_cur_sql, (doc_id, rev, doc_str))
                cur.execute(put_hist_sql, (rev, doc_id, doc_str))
            else:
                cur.execute(del_cur_sql, (doc_id, rev))
                cur.execute(del_hist_sql, (rev, doc_id))
            if rev % batch_size == 0:
                cur.execute("COMMIT")
                in_tx = False
    if in_tx:
        cur.execute("COMMIT")
    write_elapsed = time.perf_counter() - t0

    read_expr = "CASE WHEN deleted = 0 THEN doc ELSE NULL END" if storage_format == "text" else "CASE WHEN deleted = 0 THEN json(doc) ELSE NULL END"
    hist_sql = f"SELECT rev, deleted, {read_expr} FROM doc_history WHERE id = ? ORDER BY rev ASC"
    get_rev_sql = (
        f"SELECT rev, deleted, {read_expr} FROM doc_history "
        f"WHERE id = ? AND rev <= ? ORDER BY rev DESC LIMIT 1"
    )

    hist_lat_us: list[float] = []
    hist_hasher = hashlib.sha256()
    for qid in history_ids:
        tq0 = time.perf_counter()
        rows = conn.execute(hist_sql, (qid,)).fetchall()
        hist_lat_us.append((time.perf_counter() - tq0) * 1e6)
        hist_hasher.update(f"{qid}:{len(rows)}:{rows[-1][0] if rows else 0}\n".encode("utf-8"))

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
            parsed = json.loads(row[2])
            rev_hasher.update(
                f"{qid}@{target_rev}->{row[0]}:{parsed['status']}:{parsed['score']}\n".encode("utf-8")
            )
        else:
            rev_hasher.update(f"{qid}@{target_rev}->NONE\n".encode("utf-8"))

    disk_bytes = total_db_bytes(db_path)
    conn.close()

    return {
        "engine": f"sqlite_{storage_format}",
        "sync_mode": sync_mode,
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
        "disk_bytes": disk_bytes,
        "peak_rss_mib": round(peak_rss_mib(), 2),
    }


def run_batch_scaling_benchmark(
    *,
    docs_jsonl: Path,
    work_dir: Path,
    storage_format: str,
    sync_mode: str,
    batch_size: int,
    max_docs: int = 2000,
) -> dict[str, Any]:
    """Run B5: measure write throughput across batch sizes and sync modes."""
    db_path = work_dir / f"b5_{storage_format}_{sync_mode}_b{batch_size}.sqlite"
    for suffix in ("", "-wal", "-shm"):
        p = Path(f"{db_path}{suffix}")
        if p.exists():
            p.unlink()

    # Pre-load lines into RAM so we isolate SQLite write/commit cost from input file read
    lines: list[tuple[str, str]] = []
    with docs_jsonl.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            lines.append((obj["id"], line))
            if len(lines) >= max_docs:
                break

    conn = _open_conn(db_path, sync_mode)
    col_type = "TEXT" if storage_format == "text" else "BLOB"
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
            cur.execute(put_cur, (doc_id, offset, raw))
            cur.execute(put_hist, (offset, doc_id, raw))
        cur.execute("COMMIT")
    elapsed = time.perf_counter() - t0
    disk_bytes = total_db_bytes(db_path)
    conn.close()

    return {
        "engine": f"sqlite_{storage_format}",
        "sync_mode": sync_mode,
        "batch_size": batch_size,
        "docs": len(lines),
        "elapsed_s": round(elapsed, 4),
        "docs_per_s": round(len(lines) / elapsed, 1),
        "ms_per_commit": round((elapsed * 1000.0) / max(1, (len(lines) + batch_size - 1) // batch_size), 3),
        "disk_bytes": disk_bytes,
        "atomicity_note": "multi-record SQLite transaction (not equivalent to P0 single-record commit when batch_size > 1)",
    }
