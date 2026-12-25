#!/usr/bin/env python3
"""Warm end-to-end CLI reads of the same key across fixed, distinct branch heads."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import platform
import random
import sys
import tempfile
import time

from run_v4 import BINARY, BUILD, ROOT, checked, distribution, measure, metadata, sha

SEED = 42
ROUNDS = 33


def digest(rows):
    h = sha256()
    for row in rows:
        line = json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        h.update(line.encode() + b"\n")
    return h.hexdigest()


def workload(path, count):
    """Create sibling heads in a different order from their lookup order."""
    checked([BINARY, "init", path])
    names = [f"run-{i:03}" for i in range(count)]
    order = names.copy()
    random.Random(SEED).shuffle(order)
    rows = {}
    for rev, name in enumerate(order, 1):
        checked([BINARY, "branch", path, "create", name])
        doc = {"name": name, "index": rev, "enabled": True}
        value = json.dumps(doc, separators=(",", ":"))
        put = json.loads(checked([BINARY, "put", path, "meta", value, "--branch", name]))
        assert put == dict(id="meta", op="put", rev=rev)
        rows[name] = dict(branch=name, commit=2 * rev, key="meta", found=True, rev=rev, kind="json", doc=doc)
    heads = json.loads(checked([BINARY, "branch", path, "list"]))["branches"]
    assert {b["name"]: b["commit"] for b in heads} == {"main": 0, **{k: v["commit"] for k, v in rows.items()}}
    verified = json.loads(checked([BINARY, "verify", path]))
    assert verified["ok"] and verified["latest_rev"] == count and verified["transactions"] == 2 * count
    return [rows[k] for k in names]


def check_output(mode, output, expected, reference):
    rows = [json.loads(line) for raw in output for line in raw.splitlines()]
    if mode == "loop":
        # A single get omits branch and commit. Supply the pre-checked,
        # unchanged head for that invocation when comparing the envelopes.
        assert len(rows) == len(expected)
        for i, row in enumerate(rows):
            row.update(branch=expected[i]["branch"], commit=expected[i]["commit"],
                       key=row.pop("id"), found=True, kind="json")
    assert rows == expected and digest(rows) == reference


def compare(path, count):
    expected = workload(path, count)
    reference = digest(expected)
    before = sha(path)
    names = [row["branch"] for row in expected]
    commands = {
        "loop": [[BINARY, "get", path, "meta", "--branch", name] for name in names],
        "explicit": [[BINARY, "get-many", path, "--branches", ",".join(names), "--keys", "meta"]],
        "prefix": [[BINARY, "get-many", path, "--branches-prefix", "run-", "--keys", "meta"]],
    }
    samples = {mode: [] for mode in commands}
    modes = list(commands)
    for iteration in range(ROUNDS + 1):
        for mode in modes:
            start = time.perf_counter_ns()
            output = [checked(cmd) for cmd in commands[mode]]
            elapsed = (time.perf_counter_ns() - start) / 1e6
            check_output(mode, output, expected, reference)
            if iteration:
                samples[mode].append(elapsed)
        modes = modes[1:] + modes[:1]
    results = {}
    for mode, ms in samples.items():
        # Separate resource sampling keeps the time wrapper out of the timings.
        stats, output = zip(*(measure(cmd) for cmd in commands[mode]))
        check_output(mode, output, expected, reference)
        results[mode] = dict(**distribution(ms), p99_ms=sorted(ms)[math.ceil(len(ms) * .99) - 1],
                             peak_bytes=max(s["peak_bytes"] for s in stats), cli_calls=len(commands[mode]))
        print(f"{count:3} branches / {mode:8}  median {results[mode]['p50_ms']:.3f} ms  "
              f"p95 {results[mode]['p95_ms']:.3f} ms", flush=True)
    assert sha(path) == before
    return dict(branches=count, key="meta", db_bytes=path.stat().st_size,
                normalized_sha256=reference, results=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default="blood")
    parser.add_argument("--out", type=Path, default=BUILD / "get-many-measurements.json")
    args = parser.parse_args()
    if not __debug__ or platform.system() != "Darwin" or platform.machine() != "arm64":
        sys.exit("Use normal Python with assertions on Apple Silicon")
    host = metadata(args.compiler)
    host["commit"] = checked(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
    host["dirty"] = bool(checked(["git", "status", "--porcelain"], cwd=ROOT))
    report = dict(host=host, seed=SEED, rounds=ROUNDS, warmups=1, durability="durable",
                  scope="Sequential CLI launch through exit and output capture, warm filesystem cache",
                  cases=[])
    with tempfile.TemporaryDirectory(dir=BUILD) as folder:
        for count in (1, 10, 100):
            report["cases"].append(compare(Path(folder) / f"case-{count}.bdb", count))
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print("PASS normalized row hashes and unchanged database files")


if __name__ == "__main__":
    main()
