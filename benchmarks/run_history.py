#!/usr/bin/env python3
"""Measure the storage cost of the same 100k edits under different group policies."""
from __future__ import annotations

import argparse
from hashlib import sha256
import itertools
import json
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile

from run_v4 import BINARY, BUILD, HERE, MIB, checked, measure, metadata, sha, warm

INPUT = HERE / "data/history_10k_x10/mutations.jsonl"


def verify_history(binary, path, source):
    digest = sha256()
    visible = {}
    cmd = [binary, "export", path, "--format", "jsonl", "--all-revisions"]
    with source.open("rb") as f, sp.Popen(cmd, stdout=sp.PIPE) as p:
        for i, (q, r) in enumerate(zip(f, p.stdout, strict=True), 1):
            op = json.loads(q)
            op.update(rev=i, doc=op.get("doc"))
            assert json.loads(r) == op
            digest.update(r)
            if op["op"] == "delete":
                del visible[op["id"]]
            else:
                visible[op["id"]] = dict(id=op["id"], rev=i, doc=op["doc"])
        assert i == 100000 and p.wait() == 0
    return digest.hexdigest(), visible


def inspect_branch(path, expected):
    with sp.Popen([BINARY, "scan", path], stdout=sp.PIPE) as p:
        actual = list(map(json.loads, p.stdout))
        assert p.wait() == 0
        assert actual == [expected[k] for k in sorted(expected)]


def profile(binary, tmp, mode, group, legacy=False):
    path = tmp/"history.bdb"
    cli = [binary, "--durability", mode]
    checked([*cli, "init", path])
    cmd = [*cli, "batch", path] + (["--atomic"] if group > 1 else [])
    elapsed = peak = calls = n = 0
    with INPUT.open("rb") as stream:
        while chunk := list(itertools.islice(stream, group if group > 1 else 100000)):
            stat, raw = measure(cmd, stream=b"".join(chunk))
            elapsed += stat["wall_ms"]
            peak = max(peak, stat["peak_bytes"])
            calls += 1
            for line, answer in zip(chunk, raw.splitlines(), strict=True):
                n += 1
                op = json.loads(line)
                assert json.loads(answer) == dict(id=op["id"], rev=n, op=op["op"])
    assert n == 100000
    digest, visible = verify_history(binary, path, INPUT)
    result = dict(operations=n, cli_calls=calls, group=group, mode=mode, write_ms=elapsed,
                  peak_bytes=peak, db_bytes=path.stat().st_size, export_sha256=digest, live=len(visible))
    if not legacy:
        stat, raw = measure([BINARY, "verify", path])
        report = json.loads(raw)
        assert report["latest_rev"] == n and report["transactions"] == n//group
        result["verify"] = {**stat, **report}
        inspect_branch(path, visible)
        if group == 1:
            for label, flags in [("packed", []), ("retained", ["--keep-last", "10000"])]:
                copy = tmp / label
                stat, raw = measure([*cli, "compact", path, "--output", copy, *flags])
                report = json.loads(raw)
                assert report["latest_rev"] == n
                result[label] = {**stat, **{k: v for k,v in report.items() if k != "output"}}
                inspect_branch(copy, visible)
                assert json.loads(checked([BINARY, "verify", copy]))["latest_rev"] == n
                if not flags:
                    assert verify_history(BINARY, copy, INPUT)[0] == digest
                copy.unlink()
    path.unlink()
    return result


def full_overlay(tmp, binary=BINARY):
    """Measure a worst-count pending window with a large total payload."""
    path = tmp/"overlay"
    checked([binary, "init", path])
    edits = [dict(op="put", id="x"+str(i), text="a"*920) for i in range(512)]
    data = b"\n".join(json.dumps(r).encode() for r in edits)
    checked([binary, "--durability", "buffered", "batch", path], input=data)
    status = json.loads(checked([binary, "status", path]))
    assert status["tail_rows"] == 512
    expected = dict(id="x0", type="text", text=edits[0]["text"], rev=1)
    command = [binary, "get", path, "x0"]
    answer = checked(command)
    assert json.loads(answer) == expected
    # Compare every raw reply outside its timer, including the resource sample.
    result = warm(command, answer, 31, decode=lambda raw: raw)
    result["sha256"] = sha256(answer).hexdigest()
    assert result["p95_ms"] <= 25 and result["peak_bytes"] <= 16*MIB
    verified = json.loads(checked([binary, "verify", path]))
    assert verified["ok"] and verified["latest_rev"] == len(edits)
    return dict(status=status, input_sha256=sha256(data).hexdigest(), get=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=BUILD / "history-measurements.json")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--legacy", type=Path)
    mode.add_argument("--overlay-only", type=Path, metavar="CLI",
                      help="Measure the full 512-edit tail with this trusted CLI and skip the 100k dataset")
    parser.add_argument("--compiler", default="blood")
    args = parser.parse_args()
    if not __debug__ or not shutil.which(args.compiler):
        sys.exit("Use normal Python with assertions and provide the Blood compiler")
    if args.overlay_only:
        binary = args.overlay_only.resolve(strict=True)
        with tempfile.TemporaryDirectory(dir=BUILD) as d:
            overlay = full_overlay(Path(d), binary)
        report = dict(host=metadata(shutil.which(args.compiler), binary), full_overlay=overlay)
        args.out.write_text(json.dumps(report, indent=2) + "\n")
        print(f"PASS 512 pending rows, p50 {overlay['get']['p50_ms']:.3f} ms, SHA-256 {overlay['get']['sha256']}")
        return
    manifest = INPUT.with_name("manifest.json")
    if not manifest.exists():
        checked([sys.executable, HERE / "generate.py", "--profile", "history_10k_x10"])
    m = json.loads(manifest.read_text())
    assert m["seed"] == 42 and sha(INPUT) == m["files"]["mutations.jsonl"]["sha256"]
    report = dict(host=metadata(shutil.which(args.compiler)), input_sha256=sha(INPUT), cases={})
    with tempfile.TemporaryDirectory(dir=BUILD) as d:
        cases = report["cases"]
        tmp = Path(d)
        report["full_overlay"] = full_overlay(tmp)
        if args.legacy:
            assert checked([args.legacy, "--version"]).strip() == b"blooddb 0.1.0-experimental"
            report["legacy_sha256"] = sha(args.legacy)
            cases["legacy"] = profile(args.legacy, tmp, "buffered", 1, legacy=True)
        for group, mode in [(1,"buffered"), (1000,"buffered"), (10000,"buffered"), (10000,"durable")]:
            print("Run", group, mode, flush=True)
            row = cases[f"{mode}-{group}"] = profile(BINARY, tmp, mode, group)
            print(f"{row['write_ms']:.2f} ms, file {row['db_bytes']/MIB:.2f} MiB, peak {row['peak_bytes']/MIB:.2f} MiB",
                  flush=True)
        assert len({v["export_sha256"] for v in cases.values()}) == 1
    args.out.write_text(json.dumps(report, indent=2)+"\n")
    print("PASS all 100k revisions, latest values, compaction and retention")


if __name__ == "__main__":
    main()
