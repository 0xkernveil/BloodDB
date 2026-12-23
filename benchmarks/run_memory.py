#!/usr/bin/env python3
"""Check native v0.4+ exact search against an independent f64 implementation."""
from __future__ import annotations

import argparse
import array
import base64
import hashlib
import json
import math
from pathlib import Path
import random
import shutil
import sys
import tempfile

from run_v4 import BINARY, BUILD, MIB, checked, measure, metadata, warm


def key(i):
    return f"note/{i:05d}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default="blood")
    parser.add_argument("--out", type=Path, default=BUILD / "memory-measurements.json")
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    if not __debug__ or sys.byteorder != "little" or array.array("f").itemsize != 4:
        sys.exit("Use normal Python with assertions and little-endian 4-byte floats")
    n, dims, k, samples = (100, 19, 10, 3) if args.quick else (10000, 768, 10, 31)
    rng = random.Random(3917)
    order = list(range(n))
    rng.shuffle(order)
    vectors = [array.array("f", (rng.random()*2 - 1 for _ in range(dims))) for i in range(n)]
    norms = [math.sqrt(math.fsum(x*x for x in v)) for v in vectors]
    checksum = hashlib.sha256()
    for i in order:
        checksum.update(vectors[i])
    compiler = shutil.which(args.compiler)
    if compiler is None:
        sys.exit("Missing compiler")
    report = dict(host=metadata(compiler), quick=args.quick, seed=3917, rows=n, dims=dims, top=k,
                  shuffled_f32le_sha256=checksum.hexdigest(), batches=[], reference=[])
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        path = Path(tmp)/"test.bdb"

        def run(op, *argv, db=path):
            return json.loads(checked([BINARY, op, db, *argv]))

        run("init", "--memory")
        for start in range(0, n, 500):
            group = order[start:start+500]
            lines = [json.dumps({"op": "vector", "id": key(i),
                                 "base64": base64.b64encode(vectors[i]).decode()}) for i in group]
            stats, raw = measure([BINARY, "batch", path, "--atomic"], stream=("\n".join(lines)+"\n").encode())
            assert [r["id"] for r in map(json.loads, raw.splitlines())] == ["@vector/"+key(i) for i in group]
            report["batches"].append(stats)
        assert run("verify")["latest_rev"] == n
        report["db_bytes"] = path.stat().st_size
        run("snapshot", "create", "base")
        run("branch", "create", "worker")
        run("put", key(0), "--type", "text", "Synthetic document", "--branch", "worker")
        run("edge", "add", key(0), "refers", key(1), "--branch", "worker")
        for q in (0, n // 2, n-1):
            # Score and sort all candidates, including the query. No engine
            # code or fixed expected IDs are used to produce this oracle.
            expected = []
            for i, v in enumerate(vectors):
                score = math.fsum(x*y for x, y in zip(vectors[q], v)) / (norms[q]*norms[i])
                expected.append((score, key(i)))
            expected.sort(key=lambda t: (-t[0], t[1]))
            opts = ["search", "--id", key(q), "--branch", "worker", "--limit", str(k)]
            actual = run("vector", *opts)
            assert actual["scanned"] == n and actual["skipped_dimensions"] == 0
            assert [r["id"] for r in actual["hits"]] == [row[1] for row in expected[:k]]
            err = max(abs(a["score"]-b[0]) for a, b in zip(actual["hits"], expected[:k], strict=True))
            assert err <= 1e-5
            report["reference"].append(dict(id=key(q), max_error=err, hits=actual["hits"]))
            if q == 0:
                report["search"] = warm([BINARY, "vector", path, *opts], actual, samples)
                baseline = actual["hits"]
        # Remove the best hit on only one branch. Scores in the snapshot
        # and main must remain stable until we publish the merge.
        run("vector", "delete", key(0), "--branch", "worker")
        raw = vectors[0].tobytes()

        def nearest(*selector, db=path):
            result = json.loads(checked([BINARY, "vector", db, "search", "--f32le", *selector], input=raw))
            return result["hits"]

        assert nearest() == nearest("--snapshot", "base") == baseline
        updated = nearest("--branch", "worker")
        assert updated[:k-1] == baseline[1:]
        assert run("diff", "main", "worker")["count"] == 3
        assert run("merge", "worker")["changes"] == 3
        assert nearest() == updated
        assert run("edge", "list", key(0))["to"] == key(1)
        packed = Path(tmp)/"packed"
        run("compact", "--output", packed)
        run("verify", db=packed)
        assert nearest(db=packed) == updated
        assert nearest("--snapshot", "base", db=packed) == baseline
        archive = Path(tmp)/"archive"
        restored = Path(tmp)/"restored"
        run("dump", "--output", archive)
        run("load", archive, db=restored)
        assert nearest(db=restored) == updated
        assert run("verify", db=restored)["latest_rev"] == n+6
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    stats = report["search"]
    print(f"{n} × {dims}, {samples} CLI samples. p50 {stats['p50_ms']:.3f} ms, "
          f"p95 {stats['p95_ms']:.3f} ms, peak {stats['peak_bytes']/MIB:.2f} MiB")
    if not args.quick:
        assert stats["p95_ms"] <= 100 and stats["peak_bytes"] <= 96*MIB
        print("PASS end-to-end memory budgets, three independent rankings and versioned interchange")


if __name__ == "__main__":
    main()
