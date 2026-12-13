#!/usr/bin/env python3
"""Deterministic synthetic dataset generator for BloodDB benchmarks.

Generates reproducible JSONL corpora, seeded lookup lists, and versioned
mutation streams with a SHA-256 manifest. Never commits large data to Git.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import statistics
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "benchmarks/data"

STATUSES = ("open", "pending", "in_progress", "completed", "archived")
REGIONS = ("us-east", "us-west", "eu-central", "ap-northeast")
SERVICES = ("ingest", "index", "query", "auth", "billing", "notify")
TAGS_POOL = ("alpha", "beta", "canary", "storage", "json", "v0", "cli", "audit")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _make_flat_doc(rng: random.Random, doc_id: str, rev_hint: int = 0) -> dict[str, Any]:
    """~128 B compact flat JSON object."""
    return {
        "id": doc_id,
        "status": STATUSES[(rev_hint + rng.randrange(len(STATUSES))) % len(STATUSES)],
        "score": rng.randint(0, 10000),
        "region": REGIONS[rng.randrange(len(REGIONS))],
        "active": bool(rng.getrandbits(1)),
    }


def _make_nested_doc(
    rng: random.Random, doc_id: str, rev_hint: int = 0, extra_pad: int = 0
) -> dict[str, Any]:
    """~1 KiB nested JSON object with mix of repeated and random fields."""
    pad_len = max(120, 420 + extra_pad)
    # Deterministic printable filler (not compressible to 1 repeated byte)
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789-_ "
    note = "".join(alphabet[rng.randrange(len(alphabet))] for _ in range(pad_len))
    return {
        "id": doc_id,
        "status": STATUSES[(rev_hint + rng.randrange(len(STATUSES))) % len(STATUSES)],
        "score": rng.randint(0, 100000),
        "service": SERVICES[rng.randrange(len(SERVICES))],
        "region": REGIONS[rng.randrange(len(REGIONS))],
        "tags": [TAGS_POOL[rng.randrange(len(TAGS_POOL))] for _ in range(4)],
        "metrics": {
            "latency_ms": round(rng.uniform(0.5, 250.0), 3),
            "bytes_in": rng.randint(64, 65536),
            "bytes_out": rng.randint(64, 65536),
            "retries": rng.randint(0, 5),
        },
        "meta": {
            "owner": f"user-{rng.randint(1, 500):04d}",
            "rev_hint": rev_hint,
            "flags": {"beta": bool(rng.getrandbits(1)), "audited": True},
        },
        "summary": note,
    }


def _size_stats(sizes: list[int]) -> dict[str, Any]:
    if not sizes:
        return {"count": 0}
    sorted_s = sorted(sizes)
    n = len(sorted_s)
    return {
        "count": n,
        "min_bytes": sorted_s[0],
        "p50_bytes": sorted_s[n // 2],
        "p95_bytes": sorted_s[min(n - 1, int(n * 0.95))],
        "max_bytes": sorted_s[-1],
        "mean_bytes": round(statistics.fmean(sorted_s), 2),
    }


def generate_documents_profile(
    profile_name: str,
    *,
    num_docs: int,
    seed: int,
    lookup_count: int = 1000,
    nested_ratio: float = 0.5,
) -> dict[str, Any]:
    out_dir = DATA_DIR / profile_name
    out_dir.mkdir(parents=True, exist_ok=True)
    docs_path = out_dir / "docs.jsonl"
    lookups_path = out_dir / "lookups.json"
    manifest_path = out_dir / "manifest.json"

    rng = random.Random(seed)
    sample_sizes: list[int] = []
    sample_stride = max(1, num_docs // 5000)

    with docs_path.open("w", encoding="utf-8", newline="\n") as f:
        for i in range(num_docs):
            doc_id = f"doc-{i:08d}"
            if rng.random() < nested_ratio:
                doc = _make_nested_doc(rng, doc_id)
            else:
                doc = _make_flat_doc(rng, doc_id)
            line = json.dumps(doc, separators=(",", ":"), ensure_ascii=False)
            f.write(line)
            f.write("\n")
            if i % sample_stride == 0:
                sample_sizes.append(len(line.encode("utf-8")))

    # Seeded random lookups: 80% existing, 20% missing
    rng_q = random.Random(seed + 1001)
    n_exist = int(lookup_count * 0.8)
    n_miss = lookup_count - n_exist
    lookup_ids = [f"doc-{rng_q.randrange(num_docs):08d}" for _ in range(n_exist)]
    lookup_ids.extend(f"missing-{i:06d}" for i in range(n_miss))
    rng_q.shuffle(lookup_ids)
    lookups_path.write_text(json.dumps(lookup_ids, indent=None) + "\n", encoding="utf-8")

    manifest = {
        "profile": profile_name,
        "kind": "documents",
        "seed": seed,
        "num_docs": num_docs,
        "nested_ratio": nested_ratio,
        "files": {
            "docs.jsonl": {
                "bytes": docs_path.stat().st_size,
                "sha256": _sha256_file(docs_path),
            },
            "lookups.json": {
                "count": len(lookup_ids),
                "bytes": lookups_path.stat().st_size,
                "sha256": _sha256_file(lookups_path),
            },
        },
        "payload_size_sample": _size_stats(sample_sizes),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def generate_history_profile(
    profile_name: str,
    *,
    unique_ids: int,
    versions_per_id: int,
    seed: int,
    tombstone_rate: float = 0.05,
    query_count: int = 1000,
) -> dict[str, Any]:
    out_dir = DATA_DIR / profile_name
    out_dir.mkdir(parents=True, exist_ok=True)
    ops_path = out_dir / "mutations.jsonl"
    queries_path = out_dir / "history_queries.json"
    manifest_path = out_dir / "manifest.json"

    rng = random.Random(seed)
    total_ops = unique_ids * versions_per_id
    live_state = [False] * unique_ids
    version_counts = [0] * unique_ids
    tombstones = 0
    puts = 0
    sample_sizes: list[int] = []
    sample_stride = max(1, total_ops // 5000)

    # Interleave updates across IDs in realistic round-robin + shuffled waves
    with ops_path.open("w", encoding="utf-8", newline="\n") as f:
        op_idx = 0
        for wave in range(versions_per_id):
            order = list(range(unique_ids))
            rng.shuffle(order)
            for idx in order:
                doc_id = f"ent-{idx:06d}"
                ver = version_counts[idx]
                version_counts[idx] += 1
                # Emit tombstone only if currently live and not on initial wave 0
                if wave > 0 and live_state[idx] and rng.random() < tombstone_rate:
                    entry = {"op": "delete", "id": doc_id}
                    live_state[idx] = False
                    tombstones += 1
                else:
                    # Vary payload size across revisions (real size changes)
                    extra = rng.choice([-250, 0, 250, 600])
                    doc = _make_nested_doc(rng, doc_id, rev_hint=ver, extra_pad=extra)
                    entry = {"op": "put", "id": doc_id, "doc": doc}
                    live_state[idx] = True
                    puts += 1
                line = json.dumps(entry, separators=(",", ":"), ensure_ascii=False)
                f.write(line)
                f.write("\n")
                if op_idx % sample_stride == 0:
                    sample_sizes.append(len(line.encode("utf-8")))
                op_idx += 1

    # Seeded queries for history(id) and get(id, rev)
    rng_q = random.Random(seed + 2002)
    history_ids = [f"ent-{rng_q.randrange(unique_ids):06d}" for _ in range(query_count)]
    rev_queries = [
        {
            "id": f"ent-{rng_q.randrange(unique_ids):06d}",
            "rev": rng_q.randint(1, total_ops),
        }
        for _ in range(query_count)
    ]
    queries_path.write_text(
        json.dumps({"history_ids": history_ids, "rev_queries": rev_queries}) + "\n",
        encoding="utf-8",
    )

    manifest = {
        "profile": profile_name,
        "kind": "history",
        "seed": seed,
        "unique_ids": unique_ids,
        "versions_per_id": versions_per_id,
        "total_ops": total_ops,
        "puts": puts,
        "tombstones": tombstones,
        "files": {
            "mutations.jsonl": {
                "bytes": ops_path.stat().st_size,
                "sha256": _sha256_file(ops_path),
            },
            "history_queries.json": {
                "bytes": queries_path.stat().st_size,
                "sha256": _sha256_file(queries_path),
            },
        },
        "op_size_sample": _size_stats(sample_sizes),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def generate_repetitive_profile(
    profile_name: str,
    *,
    num_docs: int,
    unique_payload_templates: int,
    seed: int,
) -> dict[str, Any]:
    """Generate a highly repetitive corpus to measure CAS whole-doc dedup honestly."""
    out_dir = DATA_DIR / profile_name
    out_dir.mkdir(parents=True, exist_ok=True)
    docs_path = out_dir / "docs.jsonl"
    manifest_path = out_dir / "manifest.json"

    rng = random.Random(seed)
    # Build deterministic payload templates (excluding id)
    templates: list[dict[str, Any]] = []
    for t in range(unique_payload_templates):
        tpl = _make_nested_doc(rng, f"tpl-{t:05d}", rev_hint=t)
        tpl.pop("id", None)
        templates.append(tpl)

    seen_body_hashes: set[str] = set()
    seen_full_hashes: set[str] = set()
    total_body_bytes = 0
    unique_body_bytes = 0
    total_full_bytes = 0
    unique_full_bytes = 0
    sample_sizes: list[int] = []
    sample_stride = max(1, num_docs // 5000)

    with docs_path.open("w", encoding="utf-8", newline="\n") as f:
        for i in range(num_docs):
            doc_id = f"cfg-{i % max(1, num_docs // 10):06d}"
            # 70% reuse one of the small template pool, 30% unique payload
            if rng.random() < 0.70:
                body = templates[rng.randrange(unique_payload_templates)]
            else:
                body = _make_nested_doc(rng, doc_id, rev_hint=i)
                body.pop("id", None)
            body_bytes = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            bh = hashlib.sha256(body_bytes).hexdigest()
            total_body_bytes += len(body_bytes)
            if bh not in seen_body_hashes:
                seen_body_hashes.add(bh)
                unique_body_bytes += len(body_bytes)

            full_doc = {"id": doc_id, **body}
            line = json.dumps(full_doc, separators=(",", ":"), ensure_ascii=False)
            full_bytes = line.encode("utf-8")
            fh = hashlib.sha256(full_bytes).hexdigest()
            total_full_bytes += len(full_bytes)
            if fh not in seen_full_hashes:
                seen_full_hashes.add(fh)
                unique_full_bytes += len(full_bytes)

            f.write(line)
            f.write("\n")
            if i % sample_stride == 0:
                sample_sizes.append(len(full_bytes))

    body_savings_pct = round(
        (1.0 - (unique_body_bytes / max(1, total_body_bytes))) * 100.0, 2
    )
    full_savings_pct = round(
        (1.0 - (unique_full_bytes / max(1, total_full_bytes))) * 100.0, 2
    )
    manifest = {
        "profile": profile_name,
        "kind": "repetitive_dedup_eval",
        "seed": seed,
        "num_docs": num_docs,
        "unique_full_docs_with_id": len(seen_full_hashes),
        "theoretical_full_doc_dedup_savings_pct": full_savings_pct,
        "unique_bodies_without_id": len(seen_body_hashes),
        "theoretical_body_only_dedup_savings_pct": body_savings_pct,
        "note": "BloodDB import stores full JSON including id; full_doc_dedup_savings_pct reflects true whole-doc CAS ceiling.",
        "files": {
            "docs.jsonl": {
                "bytes": docs_path.stat().st_size,
                "sha256": _sha256_file(docs_path),
            }
        },
        "payload_size_sample": _size_stats(sample_sizes),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


PROFILES = {
    "smoke": lambda seed: {
        "docs": generate_documents_profile("smoke_docs", num_docs=1_000, seed=seed, lookup_count=500),
        "history": generate_history_profile("smoke_history", unique_ids=200, versions_per_id=5, seed=seed, query_count=200),
    },
    "standard_100k": lambda seed: generate_documents_profile(
        "standard_100k", num_docs=100_000, seed=seed, lookup_count=1_000
    ),
    "repetitive_100k": lambda seed: generate_repetitive_profile(
        "repetitive_100k", num_docs=100_000, unique_payload_templates=500, seed=seed
    ),
    "history_10k_x10": lambda seed: generate_history_profile(
        "history_10k_x10", unique_ids=10_000, versions_per_id=10, seed=seed, query_count=1_000
    ),
    "history_10k_x100": lambda seed: generate_history_profile(
        "history_10k_x100", unique_ids=10_000, versions_per_id=100, seed=seed, query_count=1_000
    ),
    "standard_1m": lambda seed: generate_documents_profile(
        "standard_1m", num_docs=1_000_000, seed=seed, lookup_count=1_000, nested_ratio=0.8
    ),
    "large_10g": lambda seed: generate_documents_profile(
        "large_10g", num_docs=10_000_000, seed=seed, lookup_count=1_000, nested_ratio=1.0
    ),
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate deterministic BloodDB benchmark datasets")
    parser.add_argument("--profile", choices=list(PROFILES.keys()), required=True)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    result = PROFILES[args.profile](args.seed)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
