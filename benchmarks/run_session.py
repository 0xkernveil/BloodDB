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
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(rows):
    return hashlib.sha256(json.dumps(rows, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def percentile(samples, pct):
    ordered = sorted(samples)
    rank = max(1, int(round(pct / 100 * len(ordered))))
    return ordered[min(rank, len(ordered)) - 1]


def prepare(db, n):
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
    transcript = []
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
        # Outside the timer, verify every write and read against its round.
        for i, raw in enumerate(rows):
            expected = {"i": i, "text": f"value-{i}"} if i % 4 else {"i": i, "round": round_id}
            if json.loads(raw) != expected:
                raise SystemExit(f"Wrong mixed read at round {round_id}, key {keys[i]}")
        transcript.append(digest(rows))
    return samples, transcript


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


def measure(work, args, sdk, library):
    path = work / "session.bdb"

    def one(db=path):
        return sdk.Database(db, library=library, buffered=True)

    def many(db=path):
        return sdk.Session(db, library=library, buffered=True)

    keys = prepare(one(), args.keys)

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
    one_mixed, one_mixed_rows = time_mixed(lambda: one(one_mixed_path), keys, args.rounds)
    many_mixed, many_mixed_rows = time_mixed(lambda: many(session_mixed_path), keys, args.rounds)
    if one_mixed_rows != many_mixed_rows:
        raise SystemExit("one-shot and session mixed results diverged")

    return {
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "library_sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
        "sdk_sha256": hashlib.sha256(Path(sdk.__file__).read_bytes()).hexdigest(),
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
        "mixed_sha256": one_mixed_rows[-1],  # v0.7.0 comparison field
        "all_mixed_rounds_sha256": digest(one_mixed_rows),
        "one_shot_reads": summarize("one-shot reads", one_reads),
        "session_reads": summarize("session reads", many_reads),
        "one_shot_mixed": summarize("one-shot mixed", one_mixed),
        "session_mixed": summarize("session mixed", many_mixed),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keys", type=int, default=64)
    parser.add_argument("--rounds", type=int, default=21)
    parser.add_argument("--artifacts", type=Path, default=ROOT / "build",
                        help="Directory with the library and optionally its frozen Python SDK")
    parser.add_argument("--out", type=Path, default=ROOT / "build" / "session-measurements.json")
    args = parser.parse_args()
    if args.rounds < 1 or args.keys < 1:
        parser.error("Use positive rounds and key counts")
    artifacts = args.artifacts.resolve()
    sys.path[:0] = [str(artifacts), str(ROOT / "bindings/python")]
    import blooddb as sdk
    library = artifacts / ("libblooddb.dylib" if sys.platform == "darwin" else "libblooddb.so")
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
        report = measure(Path(tmp), args, sdk, library)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in report if k.endswith("reads") or k.endswith("mixed") or k in {
        "keys", "durability", "read_sha256", "mixed_sha256", "all_mixed_rounds_sha256"}}, indent=2))


if __name__ == "__main__":
    main()
