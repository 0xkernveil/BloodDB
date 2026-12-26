"""Compare one-shot native calls with a reusable session handle.

This is a local latency check, not a product-wide performance claim. It times
repeated point reads and mixed read/write operations against one format 2 file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bindings/python"))
from blooddb import Database, Session  # noqa: E402


def digest(rows):
    return hashlib.sha256(json.dumps(rows, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def percentile(samples, pct):
    ordered = sorted(samples)
    rank = max(1, int(round(pct / 100 * len(ordered))))
    return ordered[min(rank, len(ordered)) - 1]


def prepare(path, n):
    db = Database(path, buffered=True)
    db.result("init")
    for i in range(n):
        db.put(f"k{i}", {"i": i, "text": f"value-{i}"})
    return [f"k{i}" for i in range(n)]


def time_reads(factory, keys, rounds):
    samples = []
    answers = None
    for _ in range(rounds):
        client = factory()
        started = time.perf_counter()
        rows = [client.get(key).decode() for key in keys]
        samples.append(time.perf_counter() - started)
        if hasattr(client, "close"):
            client.close()
        if answers is None:
            answers = rows
        elif rows != answers:
            raise SystemExit("read results changed between rounds")
    return samples, answers


def time_mixed(factory, keys, rounds):
    samples = []
    last = None
    for round_id in range(rounds):
        client = factory()
        started = time.perf_counter()
        rows = []
        for i, key in enumerate(keys):
            if i % 4 == 0:
                client.put(key, {"i": i, "round": round_id})
            rows.append(client.get(key).decode())
        samples.append(time.perf_counter() - started)
        if hasattr(client, "close"):
            client.close()
        last = rows
    return samples, last


def summarize(name, samples):
    return {
        "name": name,
        "rounds": len(samples),
        "median_s": statistics.median(samples),
        "p95_s": percentile(samples, 95),
        "min_s": min(samples),
        "max_s": max(samples),
        "samples_s": samples,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keys", type=int, default=64)
    parser.add_argument("--rounds", type=int, default=21)
    parser.add_argument("--out", type=Path, default=ROOT / "build" / "session-measurements.json")
    args = parser.parse_args()

    work = ROOT / "build" / "session-bench"
    work.mkdir(parents=True, exist_ok=True)
    path = work / "session.bdb"
    if path.exists():
        path.unlink()
    keys = prepare(path, args.keys)

    one = lambda: Database(path, buffered=True)
    many = lambda: Session(path, buffered=True)

    # Warm the file and both call paths once before measurement.
    time_reads(one, keys, 1)
    time_reads(many, keys, 1)

    one_reads, one_rows = time_reads(one, keys, args.rounds)
    many_reads, many_rows = time_reads(many, keys, args.rounds)
    if one_rows != many_rows:
        raise SystemExit("one-shot and session reads diverged")

    one_mixed_path = work / "one-shot-mixed.bdb"
    session_mixed_path = work / "session-mixed.bdb"
    shutil.copyfile(path, one_mixed_path)
    shutil.copyfile(path, session_mixed_path)
    one_mixed, one_mixed_rows = time_mixed(lambda: Database(one_mixed_path, buffered=True), keys, args.rounds)
    many_mixed, many_mixed_rows = time_mixed(lambda: Session(session_mixed_path, buffered=True), keys, args.rounds)
    if digest(one_mixed_rows) != digest(many_mixed_rows):
        raise SystemExit("one-shot and session mixed results diverged")

    report = {
        "commit": os.popen("git rev-parse HEAD").read().strip(),
        "host": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "python": sys.version.split()[0],
            "cpu_count": os.cpu_count(),
        },
        "keys": args.keys,
        "durability": "buffered",
        "read_sha256": digest(one_rows),
        "mixed_sha256": digest(one_mixed_rows),
        "one_shot_reads": summarize("one-shot reads", one_reads),
        "session_reads": summarize("session reads", many_reads),
        "one_shot_mixed": summarize("one-shot mixed", one_mixed),
        "session_mixed": summarize("session mixed", many_mixed),
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in report if k.endswith("reads") or k.endswith("mixed") or k in {
        "keys", "durability", "read_sha256", "mixed_sha256"}}, indent=2))


if __name__ == "__main__":
    main()
