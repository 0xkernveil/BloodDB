"""Plain JSONL streaming baseline (architecture reference, NOT language speed).

Demonstrates the cost of scanning unindexed JSONL files vs indexed storage and
provides a clean independent SHA-256 verification hash for B2 projection parity.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time
from typing import Any


def run_jsonl_baseline(
    *,
    docs_jsonl: Path,
    lookups_json: Path,
    work_dir: Path,
    sample_lookups: int = 25,
) -> dict[str, Any]:
    raw_bytes = docs_jsonl.stat().st_size
    copy_path = work_dir / "copied.jsonl"
    lookup_ids: list[str] = json.loads(lookups_json.read_text(encoding="utf-8"))

    # B1 equivalent: streaming JSON validation + write out
    t0 = time.perf_counter()
    count = 0
    with docs_jsonl.open("r", encoding="utf-8") as fin, copy_path.open(
        "w", encoding="utf-8", newline="\n"
    ) as fout:
        for line in fin:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict) or not isinstance(obj.get("id"), str):
                raise ValueError("Invalid JSONL line")
            fout.write(line)
            fout.write("\n")
            count += 1
    b1_elapsed = time.perf_counter() - t0

    # B2: Sequential scan + field projection sorted by id + SHA-256
    t_b2 = time.perf_counter()
    projected: list[tuple[str, str, int]] = []
    with copy_path.open("r", encoding="utf-8") as fin:
        for line in fin:
            obj = json.loads(line)
            projected.append((obj["id"], obj["status"], obj["score"]))
    projected.sort(key=lambda x: x[0])
    h = hashlib.sha256()
    for doc_id, status, score in projected:
        out_line = f'{{"id":{json.dumps(doc_id)},"score":{score},"status":{json.dumps(status)}}}\n'
        h.update(out_line.encode("utf-8"))
    b2_elapsed = time.perf_counter() - t_b2

    # B3: Unindexed linear scan for a small sample of IDs (shows O(N) architecture cost)
    sample = lookup_ids[:sample_lookups]
    lat_ms: list[float] = []
    found = 0
    for target_id in sample:
        tq0 = time.perf_counter()
        hit = False
        with copy_path.open("r", encoding="utf-8") as fin:
            for line in fin:
                # Fast prefilter before json.loads (typical realistic script)
                if f'"id":"{target_id}"' in line:
                    obj = json.loads(line)
                    if obj.get("id") == target_id:
                        hit = True
        lat_ms.append((time.perf_counter() - tq0) * 1000.0)
        if hit:
            found += 1
    lat_ms.sort()

    return {
        "engine": "jsonl_python_unindexed",
        "note": "No primary index or history; demonstrates architectural value, not language speed.",
        "b1_validate_copy": {
            "docs": count,
            "input_bytes": raw_bytes,
            "elapsed_s": round(b1_elapsed, 4),
            "docs_per_s": round(count / b1_elapsed, 1),
            "mb_per_s": round((raw_bytes / (1024 * 1024)) / b1_elapsed, 2),
        },
        "b2_scan_project": {
            "docs": len(projected),
            "elapsed_s": round(b2_elapsed, 4),
            "mb_per_s": round((raw_bytes / (1024 * 1024)) / b2_elapsed, 2),
            "output_sha256": h.hexdigest(),
        },
        "b3_linear_scan_sample": {
            "queries": len(sample),
            "found": found,
            "p50_ms": round(lat_ms[len(lat_ms) // 2], 3),
            "p95_ms": round(lat_ms[min(len(lat_ms) - 1, int(len(lat_ms) * 0.95))], 3),
        },
        "disk_bytes": copy_path.stat().st_size,
    }
