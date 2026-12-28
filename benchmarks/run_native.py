#!/usr/bin/env python3
"""macOS BloodDB G3 measurements. Build first with make build. No publication."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
import plistlib
import re
import sqlite3
import statistics as stats
import subprocess as sp
import sys
import tempfile
import time

from baselines.jsonl_baseline import run_jsonl_baseline

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = ROOT / "build"
BIN = BUILD / "blooddb"
SQL = BUILD / "sqlite_native"
READ = BUILD / "sqlite_read"
DATA = HERE / "data"
DOCS = DATA / "standard_100k/docs.jsonl"
MUT = DATA / "history_10k_x10/mutations.jsonl"
GETS = DOCS.with_name("lookups.json")
QUERIES = MUT.with_name("history_queries.json")
MIB = 1024**2
BATCH = [BIN, "--durability", "buffered"]
RESULTS = HERE / "results"
GROUPS = (1, 100, 1000, 10000)


def digest(path):
    with path.open("rb") as f:
        h = sha256()
        for block in iter(lambda: f.read(MIB), b""):
            h.update(block)
        return h.hexdigest()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


def checked(cmd, **kwargs):
    return sp.run(cmd, check=True, stdout=sp.PIPE, **kwargs).stdout


def timed(cmd, *, stdin=None, stdout=sp.PIPE):
    t = time.perf_counter_ns()
    p = sp.run(["/usr/bin/time", "-l", *cmd], stdin=stdin, stdout=stdout, stderr=sp.PIPE)
    elapsed = (time.perf_counter_ns() - t) / 1e9
    if p.returncode:
        raise RuntimeError(p.stderr[:500])
    rss = int(re.search(rb"(\d+)  maximum resident set size", p.stderr)[1])
    return {"wall_s": elapsed, "peak_bytes": rss}, p.stdout


def build_sql():
    root = Path(checked(["brew", "--prefix", "sqlite"]).decode().strip())
    for binary in (SQL, READ):
        checked(["cc", "-O3", "-Wall", "-Wextra", "-Werror", "-I"+str(root/"include"),
                 HERE/"baselines"/(binary.name + ".c"), "-L"+str(root/"lib"), "-lsqlite3", "-o", binary])
    return root / "bin/sqlite3"


def fixtures():
    hashes = {}
    for directory in (DOCS.parent, MUT.parent):
        if not (directory / "manifest.json").exists():
            checked([sys.executable, HERE / "generate.py", "--profile", directory.name])
        manifest = directory / "manifest.json"
        hashes[directory.name + "/manifest.json"] = digest(manifest)
        m = json.loads(manifest.read_text())
        assert m["seed"] == 42
        for name, info in m["files"].items():
            hashes[name] = digest(directory / name)
            assert hashes[name] == info["sha256"]
    return hashes


def stats_us(samples):
    ordered = sorted(samples)
    return {"count": len(ordered), "p50": stats.median(ordered),
            "p95": ordered[int(.95*len(ordered))], "p99": ordered[int(.99*len(ordered))]}


def native_sql(path, source, sync, group, mode="docs"):
    with source.open("rb") as rows:
        rec, result = timed([SQL, path, mode, sync, str(group)], stdin=rows)
    rec.update(json.loads(result))
    assert rec["synchronous"] == {"OFF": 0, "NORMAL": 1, "FULL_FULLFSYNC": 2}[sync]
    assert rec["fullfsync"] == int(sync == "FULL_FULLFSYNC")
    assert rec["closed"] == path.stat().st_size
    return rec


def insert_docs(path, source, sync):
    cmd = [BIN, "--durability", sync]
    checked([*cmd, "init", path])
    rec, raw = timed([*cmd, "import", path, source, "--id-field", "id"])
    rec.update(rows=json.loads(raw)["imported"], closed=path.stat().st_size)
    return rec


def full_hash(path, blood):
    h = sha256()
    if blood:
        with sp.Popen([BIN, "export", path, "--format", "jsonl", "--all-revisions"],
                      stdout=sp.PIPE) as p:
            for line in p.stdout:
                h.update((canonical(json.loads(line)) + "\n").encode())
            assert p.wait() == 0
    else:
        db = sqlite3.connect(path)
        try:
            for rev, key, deleted, doc in db.execute(
                    "SELECT rev,id,deleted,json(doc) FROM doc_history ORDER BY rev"):
                row = dict(id=key, rev=rev, op="delete" if deleted else "put",
                           doc=None if deleted else json.loads(doc))
                h.update((canonical(row) + "\n").encode())
        finally:
            db.close()
    return h.hexdigest()


def scaling(tmp, runs):
    """B5. Same 10k rows. BloodDB remains per-record even on import."""
    source = tmp / "10k.jsonl"
    with DOCS.open("rb") as f, source.open("wb") as out:
        for _ in range(100 if runs == 1 else 10000):
            out.write(next(f))
    configurations = [("blooddb", mode, 1) for mode in ("buffered", "durable")]
    configurations += [("sqlite", mode, size)
                       for mode in ("OFF", "NORMAL", "FULL_FULLFSYNC") for size in GROUPS]
    result = {"source_sha256": digest(source), "samples": {}}
    expected = None
    for i in range(-1, runs):
        print("B5 warmup" if i < 0 else f"B5 round {i+1}/{runs}", flush=True)
        for engine, mode, n in configurations[i:] + configurations[:i]:
            key = f"{engine}/{mode}/{n}"
            path = tmp / "scale.db"
            r = (insert_docs(path, source, mode) if engine == "blooddb"
                 else native_sql(path, source, mode, n))
            assert r["rows"] == (100 if runs == 1 else 10000)
            actual = full_hash(path, engine == "blooddb")
            if expected is None:
                expected = actual
            assert actual == expected, key
            if i >= 0:
                result["samples"].setdefault(key, []).append(r)
            path.unlink()
        (BUILD / "b5-progress.json").write_text(json.dumps(result, indent=2))
    result["output_sha256"] = expected
    return result


def metadata(sql_cli):
    device = checked(["df", "-P", BUILD]).splitlines()[-1].split()[0].decode()
    filesystem = plistlib.loads(checked(["diskutil", "info", "-plist", device]))["FilesystemName"]
    sources = [ROOT / "Makefile", ROOT / "scripts/build-native.sh", ROOT / "package.blood",
               *sorted((ROOT / "src").glob("*.blood")),
               Path(__file__).resolve(), HERE / "measure.blood", HERE / "generate.py",
               *sorted((HERE / "baselines").glob("*.c")), *sorted((HERE / "baselines").glob("*.py"))]
    return dict(utc=datetime.now(timezone.utc).isoformat(), cpu=checked(
        ["sysctl", "-n", "machdep.cpu.brand_string"]).decode().strip(),
        macos=platform.mac_ver()[0], arch=platform.machine(), python=platform.python_version(),
        filesystem=filesystem, memory_bytes=int(checked(["sysctl", "-n", "hw.memsize"])),
        sources={str(p.relative_to(ROOT)): digest(p) for p in sources},
        sqlite_python=sqlite3.sqlite_version, sqlite_cli=checked([sql_cli, "-version"]).decode().strip(),
        binary_sha256=digest(BIN), compiler=checked([BUILD / "toolchain/bin/blood", "--version"]).decode().strip(),
        clang=checked(["cc", "--version"]).decode().splitlines()[0], inputs=fixtures(),
        build_flags="blood --db <fresh> build -o <temp>/blooddb", cc_flags="-O3 -Wall -Wextra -Werror",
        cache="unflushed, one discarded warmup", seed=42, threads=1)


def build_meter(tmp):
    # Recompile the same production modules, only replacing the CLI entry point.
    import shutil
    project = tmp / "meter"
    src = project / "src"
    src.mkdir(parents=True)
    for path in (ROOT / "src").glob("*.blood"):
        if not path.name.endswith("_tests.blood"):
            shutil.copyfile(path, src / path.name)
    shutil.copyfile(HERE / "measure.blood", src / "measure.blood")
    manifest = (ROOT / "package.blood").read_text()
    if manifest.count('"blooddb.main"') != 1:
        raise ValueError("Expected one BloodDB CLI entry point")
    manifest = manifest.replace('"blooddb.main"', '"blooddb.meter.main"')
    (project / "package.blood").write_text(manifest)
    meter = tmp / "measure"
    checked([BUILD / "toolchain/bin/blood", "--db", "store", "build", "-o", meter], cwd=project)
    return meter


def python_sql(history, fmt, runs):
    return json.loads(checked([
        sys.executable, HERE / "baselines/sqlite_baseline.py", "--mode", "history" if history else "docs",
        "--input", MUT if history else DOCS, "--queries", QUERIES if history else GETS,
        "--format", fmt, "--schema", "history_only", "--sync", "OFF",
        "--iters", str(runs), "--batch-size", "1000",
    ]))


def query_stream(path, requests, op):
    # First response pays for replay, so use an untimed warmup on this same handle.
    h = sha256()
    latency = []
    with sp.Popen([BIN, "batch", path], stdin=sp.PIPE, stdout=sp.PIPE) as p:
        p.stdin.write(b'{"op":"get","id":"warmup"}\n')
        p.stdin.flush()
        assert json.loads(p.stdout.readline())["error"]["code"] == "ERR_NOT_FOUND"
        for item in requests:
            key = item["id"]
            message = (canonical({"op": op, **item}) + "\n").encode()
            t = time.perf_counter_ns()
            p.stdin.write(message)
            p.stdin.flush()
            raw = p.stdout.readline()
            latency.append((time.perf_counter_ns()-t)/1000)
            row = json.loads(raw)
            if op == "history":
                assert row["id"] == key
                h.update(f"ID:{key}\n".encode())
                for r in row["revisions"]:
                    deleted = int(r["op"] == "delete")
                    body = "DEL" if deleted else canonical(r["doc"])
                    h.update(f"{r['rev']}:{deleted}:{body}\n".encode())
            else:
                prefix = key + (f"@{item['rev']}->" if "rev" in item else ":")
                if "error" in row:
                    assert row["error"]["code"] == "ERR_NOT_FOUND"
                    body = "NONE"
                else:
                    assert row["id"] == key and row.get("requested_rev") == item.get("rev")
                    body = f"{row['rev']}:{canonical(row['doc'])}"
                h.update(f"{prefix}{body}\n".encode())
        p.stdin.close()
        assert p.wait(timeout=10) == 0
    return {"us": stats_us(latency), "sha256": h.hexdigest()}


def project(path):
    h = sha256()
    count = 0
    t = time.perf_counter_ns()
    with sp.Popen([BIN, "export", path, "--format", "jsonl"], stdout=sp.PIPE) as p:
        for line in p.stdout:
            row = json.loads(line)
            doc = row["doc"]
            h.update((canonical(dict(id=row["id"], status=doc["status"], score=doc["score"]))+"\n").encode())
            count += 1
        assert p.wait() == 0
    assert count == 100000
    return {"wall_s": (time.perf_counter_ns() - t) / 1e9, "sha256": h.hexdigest()}


def sqlite_reads(path, lookups):
    queries = "".join(q["id"] + "\n" for q in lookups).encode()
    lines = checked([READ, path], input=queries).splitlines()
    h = sha256()
    latency = []
    for q, line in zip(lookups, lines[1:], strict=True):
        ns, rev, doc = json.loads(line)
        latency.append(ns / 1000)
        body = f"{rev}:{canonical(doc)}" if rev else "NONE"
        h.update(f"{q['id']}:{body}\n".encode())
    return {"open_ms": int(lines[0])/1e6, "us": stats_us(latency), "sha256": h.hexdigest()}


def standard(tmp, runs):
    meter = build_meter(tmp)
    lookups = [{"id": key} for key in json.loads(GETS.read_text())]
    queries = json.loads(QUERIES.read_text())
    history = [{"id": key} for key in queries["history_ids"]]
    result = {"samples": [], "sqlite_python": {}, "history_input_bytes": MUT.stat().st_size}
    expected = {}
    for i in range(-1, runs):
        print(f"B1-B4 round {i+1}/{runs} (0 warmup)", flush=True)
        sample = {}
        for mode, source in [("docs", DOCS), ("history", MUT)]:
            db, sql = tmp/"log.bdb", tmp/"jsonb.sqlite"
            if mode == "docs":
                sample["b1"] = insert_docs(db, source, "buffered")
                sample["b2"] = project(db)
                sample["b3_batch"] = query_stream(db, lookups, "get")
                meter_result = json.loads(checked([meter, db, GETS]))
                with DOCS.open() as f:
                    expected_revs = {json.loads(line)["id"]: j for j, line in enumerate(f, 1)}
                assert meter_result["hits"] == [expected_revs.get(q["id"], 0) for q in lookups]
                assert meter_result["revisions"] == 100000
                sample["b3_engine_us"] = stats_us([n/1000 for n in meter_result["ns"]])
                sample["b6_open_ms"] = meter_result["open_ns"] / 1e6
                sample["jsonl"] = run_jsonl_baseline(
                    docs_jsonl=DOCS, lookups_json=GETS, work_dir=tmp, sample_lookups=25)
                assert sample["jsonl"]["b2_scan_project"]["output_sha256"] == sample["b2"]["sha256"]
            else:
                checked([*BATCH, "init", db])
                ack = tmp / "ack.jsonl"
                with source.open("rb") as src, ack.open("wb") as out:
                    sample["b4"], _ = timed([*BATCH, "batch", db], stdin=src, stdout=out)
                with ack.open("rb") as f, source.open("rb") as src:
                    for n, (line, origin) in enumerate(zip(f, src, strict=True), 1):
                        request = json.loads(origin)
                        assert json.loads(line) == dict(rev=n, id=request["id"], op=request["op"])
                assert n == 100000
                sample["b4"].update(rows=n, closed=db.stat().st_size)
                sample["history_batch"] = query_stream(db, history, "history")
                sample["get_rev_batch"] = query_stream(db, queries["rev_queries"], "get")
            result_sql = native_sql(sql, source, "OFF", 1000, mode)
            assert result_sql["rows"] == 100000
            sample["sqlite_c_" + mode] = result_sql
            if mode == "docs":
                sample["sqlite_c_b3"] = sqlite_reads(sql, lookups)
                assert sample["sqlite_c_b3"]["sha256"] == sample["b3_batch"]["sha256"]
            actual = full_hash(db, True)
            assert actual == full_hash(sql, False) == expected.setdefault(mode, actual)
            db.unlink()
            sql.unlink()
        if i >= 0:
            result["samples"].append(sample)
    result["full_log_sha256"] = expected
    for fmt in ["text", "jsonb"]:
        print("Python SQLite", fmt, flush=True)
        docs, hist = python_sql(False, fmt, runs), python_sql(True, fmt, runs)
        for sample in result["samples"]:
            assert sample["b2"]["sha256"] == docs["b2_output_sha256"]
            assert sample["b3_batch"]["sha256"] == docs["b3_output_sha256"]
            assert sample["history_batch"]["sha256"] == hist["history_output_sha256"]
            assert sample["get_rev_batch"]["sha256"] == hist["get_rev_output_sha256"]
        result["sqlite_python"][fmt] = dict(docs=docs, history=hist)
    return result


def cli_ms(cmd):
    t = time.perf_counter_ns()
    raw = checked(cmd)
    return (time.perf_counter_ns() - t)/1e6, raw


def open_times(tmp, sql_cli, runs):
    """Match logical data, not physical file size. The volume labels refer to v0 frames."""
    meter = build_meter(tmp)
    result = {}
    for size in ((1,) if runs == 1 else (1, 10, 100, 1000)):
        print(f"B6 {size} MiB", flush=True)
        source, db, sql = tmp/"open.jsonl", tmp/"open.bdb", tmp/"open.sqlite"
        n = size * 256
        with source.open("wb") as out:
            for i in range(n):
                key = f"k{i:08d}"
                base = '{"id":"' + key + '","pad":""}'
                pad = "a" * (4096 - 44 - len(key) - len(base))
                raw = base[:-2] + pad + '"}'
                out.write((raw+"\n").encode())
        assert insert_docs(db, source, "buffered")["rows"] == n
        assert db.stat().st_size == size*MIB + 64
        imported = native_sql(sql, source, "OFF", 1000)
        assert imported["rows"] == n
        sqlite = [sql_cli, "-batch", "-init", "/dev/null", sql]
        get = f"SELECT json(doc) FROM doc_history WHERE id='{key}' ORDER BY rev DESC LIMIT 1"
        put = """PRAGMA synchronous=OFF;
            INSERT INTO doc_history(id, deleted, doc) VALUES('probe', 0, jsonb('{}'));
            SELECT last_insert_rowid();"""
        info = {"blood_bytes": db.stat().st_size, "sqlite_bytes": sql.stat().st_size,
                "sqlite_active": imported["active"],
                "keys": n, "input_sha256": digest(source), "samples": []}
        for i in range(-1, runs):
            row = {}
            resource, body = timed([meter, db])
            read = json.loads(body)
            assert read["revisions"] == n+i+1
            row.update(open_ms=read["open_ns"]/1e6, open_peak_bytes=resource["peak_bytes"])
            resource, body = timed([READ, sql], stdin=sp.DEVNULL)
            row.update(sqlite_open_ms=int(body) / 1e6, sqlite_open_peak_bytes=resource["peak_bytes"])
            row["blood_get_ms"], a = cli_ms([BIN, "get", db, key])
            row["sqlite_get_ms"], b = cli_ms([*sqlite, get])
            assert json.loads(a) == dict(id=key, rev=n, doc=json.loads(raw))
            assert json.loads(b) == json.loads(raw)
            row["blood_put_ms"], a = cli_ms([*BATCH, "put", db, "probe", "{}"])
            row["sqlite_put_ms"], b = cli_ms([*sqlite, put])
            assert json.loads(a)["rev"] == int(b) == n+i+2
            if i >= 0:
                info["samples"].append(row)
        result[str(size)] = info
        for path in (db, source, sql):
            path.unlink()
    return {"by_mib": result}


def main():
    if not __debug__:
        raise SystemExit("Benchmarks require enabled assertions. Unset PYTHONOPTIMIZE.")
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["all", "scale", "standard", "open"], default="all")
    parser.add_argument("--smoke", action="store_true", help="one iteration, write to build only")
    opt = parser.parse_args()
    RESULTS.mkdir(exist_ok=True)
    sql_cli = build_sql()
    meta = metadata(sql_cli)
    for name in (["standard", "open", "scale"] if opt.phase == "all" else [opt.phase]):
        with tempfile.TemporaryDirectory(dir=BUILD) as d:
            tmp = Path(d)
            data = {"meta": meta, "phase": name}
            if name == "scale":
                data.update(scaling(tmp, 1 if opt.smoke else 10))
            if name == "standard":
                data.update(standard(tmp, 1 if opt.smoke else 5))
            if name == "open":
                data.update(open_times(tmp, sql_cli, 1 if opt.smoke else 10))
            if metadata(sql_cli)["sources"] != meta["sources"] or digest(BIN) != meta["binary_sha256"]:
                raise RuntimeError("The sources or binary changed during the benchmark")
            data["finished_utc"] = datetime.now(timezone.utc).isoformat()
            result = (BUILD if opt.smoke else RESULTS) / f"native_{name}.json"
            staged = result.with_suffix(".json.tmp")
            staged.write_text(json.dumps(data, indent=2) + "\n")
            staged.replace(result)
            print("saved", result.name, flush=True)


if __name__ == "__main__":
    main()
