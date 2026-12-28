#!/usr/bin/env python3
"""Apple Silicon controls for the v0.4+ admission decision. No external data."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import platform
import re
import shutil
import statistics
import subprocess as sp
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = ROOT / "build"
PROBE = ROOT / "research/vector-probe"
DOCS = HERE / "data/standard_100k/docs.jsonl"
MIB = 1024**2
BINARY = BUILD / "blooddb"


def checked(cmd, **kwargs):
    return sp.run(cmd, check=True, stdout=sp.PIPE, **kwargs).stdout


def sha(path):
    with path.open("rb") as f:
        h = sha256()
        for block in iter(lambda: f.read(MIB), b""):
            h.update(block)
    return h.hexdigest()


def measure(cmd, *, stream=None):
    """BSD time reports maximum resident set size in bytes on Darwin."""
    t0 = time.perf_counter_ns()
    run = sp.run(["/usr/bin/time", "-l", *cmd], input=stream, stdout=sp.PIPE, stderr=sp.PIPE)
    ms = (time.perf_counter_ns() - t0) / 1e6
    if run.returncode:
        raise RuntimeError(run.stderr[:600])
    peak = int(re.search(rb"(\d+)  maximum resident set size", run.stderr)[1])
    return {"wall_ms": ms, "peak_bytes": peak}, run.stdout


def distribution(ms):
    return dict(p50_ms=statistics.median(ms), p95_ms=sorted(ms)[math.ceil(len(ms)*.95)-1],
                min_ms=min(ms), max_ms=max(ms), samples_ms=ms)


def warm(cmd, expected, count, *, decode=json.loads):
    assert decode(checked(cmd)) == expected
    samples = []
    for _ in range(count):
        start = time.perf_counter_ns()
        raw = checked(cmd)
        samples.append((time.perf_counter_ns() - start) / 1e6)
        assert decode(raw) == expected
    resources, raw = measure(cmd)
    assert decode(raw) == expected
    return dict(**distribution(samples), peak_bytes=resources["peak_bytes"])


def probe(tmp, compiler):
    pkg = tmp / "probe"
    src = pkg / "src"
    src.mkdir(parents=True)
    (pkg / "package.blood").write_text('Package { name: "blooddb", src: "src", entry: "blooddb.main" }\n')
    kernel = ROOT / "src/vector_math.blood"
    shutil.copy(kernel, src)
    shutil.copy(PROBE / "main.blood", src)
    binary = pkg / "probe"
    checked([compiler, "check"], cwd=pkg)
    checked([compiler, "lint"], cwd=pkg)
    checked([compiler, "build", "-o", binary], cwd=pkg)
    asm = checked(["otool", "-tvV", binary]).decode()
    ops = [s.split("\t", 1)[1] for s in asm.splitlines() if re.search(r"\b(?:fmul|fadd)\.4s\b", s)]
    assert sum(op.startswith("fmul.4s") for op in ops) >= 3
    assert sum(op.startswith("fadd.4s") for op in ops) >= 3
    resources, out = measure([binary])
    accuracy, warmup, *values = map(json.loads, out.splitlines())
    assert accuracy["checks"] == 10009 and accuracy["max_error"] <= 1e-5
    assert warmup["pass"] == 0 and [r["pass"] for r in values] == list(range(1, 32))
    assert all(math.isfinite(r["sum"]) for r in values)
    return dict(**distribution([r["ns"]/1e6 for r in values]), **accuracy,
                peak_bytes=resources["peak_bytes"], kernel_sha256=sha(kernel), arm64=ops[:6],
                checksums=[r["sum"] for r in values])


def standard():
    manifest = DOCS.with_name("manifest.json")
    if not manifest.exists():
        checked([sys.executable, HERE / "generate.py", "--profile", "standard_100k"], cwd=ROOT)
    m = json.loads(manifest.read_text())
    assert m["seed"] == 42 and sha(DOCS) == m["files"]["docs.jsonl"]["sha256"]
    return DOCS, 100000, "doc-00099999"


def large(tmp, mib):
    path = tmp/"padded.jsonl"
    count = mib * 256
    with path.open("wb") as out:
        for i in range(count):
            key = f"k{i:08d}"
            base = '{"id":"' + key + '","pad":""}'
            pad = "a" * (4096 - 44 - len(key) - len(base))
            out.write((base[:-2] + pad + '"}\n').encode())
    return path, count, key


def roundtrip(binpath, db, source, count):
    """Compare every original document, identity, operation and revision."""
    h = sha256()
    cmd = [binpath, "export", db, "--format", "jsonl", "--all-revisions"]
    with source.open("rb") as f, sp.Popen(cmd, stdout=sp.PIPE) as p:
        for i, (raw, stored) in enumerate(zip(f, p.stdout, strict=True), 1):
            doc = json.loads(raw)
            row = json.loads(stored)
            assert row == {"id": doc["id"], "op": "put", "rev": i, "doc": doc}
            # Input files are compact JSON. Check spellings as well as equality.
            assert stored.endswith(b',"doc":' + raw.rstrip(b"\n") + b"}\n")
            h.update(stored)
        assert i == count and p.wait() == 0
    return h.hexdigest(), row


def profile(tmp, binary, data, mode, samples, imports, *, legacy=False):
    source, count, last = data
    db = tmp / "cases.bdb"
    ingest = []
    for i in range(-1 if imports > 1 else 0, imports):
        checked([binary, "--durability", mode, "init", db])
        cmd = [binary, "--durability", mode, "import", db, source, "--id-field", "id"]
        stat, raw = measure(cmd)
        assert json.loads(raw) == {"latest_rev": count, "imported": count}
        if i >= 0:
            ingest.append(stat)
        if i + 1 < imports:
            db.unlink()
    exported, last_row = roundtrip(binary, db, source, count)
    assert last_row.pop("op") == "put" and last_row["id"] == last
    get = warm([binary, "get", db, last], last_row, samples)
    result = dict(keys=count, db_bytes=db.stat().st_size, source_bytes=source.stat().st_size,
                  source_sha256=sha(source), exported_sha256=exported, imports=ingest, get=get)
    if not legacy:
        verify, raw = measure([binary, "verify", db])
        report = json.loads(raw)
        assert report["latest_rev"] == count and report["ok"]
        result["verify"] = {**verify, **report}
        before = db.stat().st_size
        snap, _ = measure([binary, "--durability", mode, "snapshot", db, "create", "base"])
        result["snapshot"] = {**snap, "bytes_added": db.stat().st_size - before}
        checked([binary, "--durability", mode, "branch", db, "create", "worker", "--snapshot", "base"])
        checked([binary, "--durability", mode, "put", db, last, "{}", "--branch", "worker"])
        assert json.loads(checked([binary, "get", db, last, "--snapshot", "base"])) == last_row
        assert json.loads(checked([binary, "get", db, last, "--branch", "worker"]))["doc"] == {}
        cmd = [binary, "diff", db, "snapshot:base", "worker"]
        expected = json.loads(checked(cmd))
        assert expected["count"] == 1 and expected["changes"][0]["id"] == last
        result["diff"] = warm(cmd, expected, samples)
        assert json.loads(checked([binary, "--durability", mode, "merge", db, "worker"]))["changes"] == 1
        assert json.loads(checked([binary, "verify", db]))["latest_rev"] == count + 2
    db.unlink()
    return result


def metadata(compiler, binary=BINARY):
    return dict(utc=datetime.now(timezone.utc).isoformat(),
                cpu=checked(["sysctl", "-n", "machdep.cpu.brand_string"]).decode().strip(),
                ram=int(checked(["sysctl", "-n", "hw.memsize"])), macos=platform.mac_ver()[0],
                arch=platform.machine(), python=platform.python_version(),
                blood=checked([compiler, "--version"]).decode().strip(),
                cli=checked([binary, "--version"]).decode().strip(), sha256=sha(binary))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default="blood")
    parser.add_argument("--legacy", type=Path, help="Optional verified local v0.1.0 binary")
    parser.add_argument("--out", type=Path, default=BUILD / "v4-measurements.json")
    parser.add_argument("--quick", action="store_true", help="Smoke run only, not gate evidence")
    parser.add_argument("--probe-only", action="store_true", help="Run the isolated SIMD accuracy and timing probe")
    opts = parser.parse_args()
    if opts.probe_only and (opts.quick or opts.legacy):
        parser.error("--probe-only runs independently of the storage controls")
    if not __debug__ or platform.system() != "Darwin" or platform.machine() != "arm64":
        sys.exit("Use normal Python with assertions on Apple Silicon")
    compiler = shutil.which(opts.compiler)
    if not compiler:
        sys.exit("Missing Blood compiler")
    compiler = str(Path(compiler).absolute())
    if opts.probe_only:
        with tempfile.TemporaryDirectory(dir=BUILD) as d:
            result = probe(Path(d), compiler)
        result["sha256"] = sha256(json.dumps(result["checksums"]).encode()).hexdigest()
        opts.out.write_text(json.dumps(result, indent=2) + "\n")
        print(f"PASS {result['checks']} checks, p50 {result['p50_ms']:.3f} ms, SHA-256 {result['sha256']}")
        return
    mib, samples = (1, 3) if opts.quick else (1000, 31)
    out = {"host": metadata(compiler), "quick": opts.quick}
    if opts.legacy:
        assert checked([opts.legacy, "--version"]).strip() == b"blooddb 0.1.0-experimental"
        out["legacy_sha256"] = sha(opts.legacy)
    with tempfile.TemporaryDirectory(dir=BUILD) as d:
        tmp = Path(d)
        simd = out["simd"] = probe(tmp, compiler)
        print("SIMD p95 ms", simd["p95_ms"], "peak MiB", simd["peak_bytes"]/MIB, flush=True)
        for label in ["100k", f"{mib}MiB"]:
            data = standard() if label == "100k" else large(tmp, mib)
            entry = out[label] = {}
            n = 1 if opts.quick or label != "100k" else 3
            if opts.legacy:
                entry["legacy"] = profile(tmp, opts.legacy, data, "buffered", min(5, samples), n, legacy=True)
            for mode in (["buffered", "durable"] if label == "100k" else ["buffered"]):
                print(label, mode, flush=True)
                result = entry[mode] = profile(tmp, BINARY, data, mode, samples, n)
                print("get p95 ms", result["get"]["p95_ms"], "peak MiB", result["get"]["peak_bytes"]/MIB, flush=True)
            assert len({v["exported_sha256"] for v in entry.values()}) == 1
    opts.out.write_text(json.dumps(out, indent=2) + "\n")
    if not opts.quick:
        assert simd["p95_ms"] <= 20 and simd["peak_bytes"] <= 64*MIB
        for label in ["100k", "1000MiB"]:
            for mode, value in out[label].items():
                if mode != "legacy":
                    assert value["get"]["p95_ms"] <= 25 and value["get"]["peak_bytes"] <= 16*MIB
                    assert value["verify"]["peak_bytes"] <= 96*MIB
                    assert max(v["peak_bytes"] for v in value["imports"]) <= 96*MIB
        print("PASS SIMD, standalone get and bulk memory budgets")


if __name__ == "__main__":
    main()
