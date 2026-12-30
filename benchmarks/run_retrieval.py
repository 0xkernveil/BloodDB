#!/usr/bin/env python3
"""Warm retrieval, version comparison, session and grouped history controls.

Use the same script and corpus for both builds. --compare checks every answer
(including scores, ranks and revisions) before printing the timing ratios.
All writes use synthetic data in a temporary directory under build/.
"""
from __future__ import annotations

import argparse
import array
import base64
import hashlib
import json
import math
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile
import time

from run_v4 import BUILD, ROOT, distribution, sha

SEED = 8021
DOCS = 2048
DIMS = 128
QUERIES = 32
HISTORY = 4096
CAPACITY = 2 * 1024 * 1024
PENDING = ("bisect_pending_192", "session_snapshot_64")
SUPPLEMENT = ("eval_dense_32", "eval_dense_lexical_32", "eval_refreshed_32", "hybrid_bisect",
              "session_get_many_dense", "session_get_many_random", "session_history_64", "mcp_hybrid_4", "vector_mixed_dimensions", *PENDING)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def key(i):
    return f"notes/{i:05d}"


def corpus():
    rng = random.Random(SEED)
    text = " ".join(f"token{j}" for j in range(40))
    docs, vectors, queries = [], [], []
    for i in range(DOCS):
        body = f"{text} topic_{i % 97} reference_{i} " + ("\u0401\u0436 CAFÉ" if i % 23 == 0 else "entry")
        if i % 5 == 4:
            docs.append(dict(op="put", id=key(i), text=body))
        else:
            doc = dict(body=body, tags=["manual", f"set_{i % 17}"], meta=dict(priority=i % 10, active=bool(i % 2)))
            docs.append(dict(op="put", id=key(i), doc=doc))
        v = array.array("f", (rng.uniform(-1, 1) for _ in range(DIMS)))
        if sys.byteorder != "little":
            v.byteswap()
        vectors.append(dict(op="vector", id=key(i), base64=base64.b64encode(v).decode()))
        if i < QUERIES:
            q = dict(id=f"q{i}", text=f"topic_{i} reference_{i}", relevant=[key(i), key(i + 97)], k=10)
            if i % 8 == 0:
                q["vector"] = [1, -1, 0, 0] * (DIMS // 4)
            queries.append(q)
    rng.shuffle(vectors)
    updates = [[dict(op="put", id=key(i), doc={"body": f"revision {i} changed"})
                for i in range(j, 64, 4)] for j in range(4)]
    return docs, vectors, updates, queries


def measure(report, name, rounds, run, *, prepare=lambda: None, finish=lambda value: value):
    samples = []
    expected = None
    for i in range(rounds + 1):
        prepare()
        start = time.perf_counter_ns()
        value = run()
        ms = (time.perf_counter_ns() - start) / 1e6
        raw = finish(value)
        answer = digest(raw if isinstance(raw, bytes) else canonical(raw))
        if i == 0:
            expected = answer
        elif answer != expected:
            raise RuntimeError(f"{name} returned a different answer in round {i}")
        else:
            samples.append(ms)
    stats = report["metrics"][name] = dict(**distribution(samples), sha256=expected)
    print(f"{name:24s} {stats['p50_ms']:10.3f} ms  {expected[:12]}", flush=True)


def check_suite(s, views, queries):
    """Check eval against separate single-query calls and an independent metric calculation."""
    rows = s.eval(queries, compare=views)["queries"]
    ranking = []
    for side, selection in (("from", {"snapshot": "base"}), ("to", {"branch": "draft"})):
        for q, row in zip(queries, rows, strict=True):
            hits = s.search(text=q["text"], vector=q.get("vector"), limit=q["k"], **selection)["hits"]
            ranking.append(hits)
            assert q["id"] == row["id"]
            ranks = [i for i, hit in enumerate(hits, 1) if hit["id"] in q["relevant"]]
            ideal = sum(1 / math.log2(i + 2) for i in range(min(q["k"], len(q["relevant"]))))
            scores = dict(recall=len(ranks) / len(q["relevant"]), mrr=1 / ranks[0] if ranks else 0,
                          ndcg=sum(1 / math.log2(i + 1) for i in ranks) / ideal)
            assert all(math.isclose(v, row[side][k], abs_tol=1e-12, rel_tol=0) for k, v in scores.items())
    return digest(canonical(ranking))


def retrieval(tmp, report, args, sdk, mcp, lib):
    path = tmp / "retrieval.bdb"
    db = sdk.Database(path, library=lib, buffered=True)
    db.result("init", "--memory")
    docs, vectors, updates, queries = corpus()
    report["inputs"]["retrieval"] = digest(canonical([docs, vectors, updates, queries]))
    for rows in (docs, vectors):
        assert len(db.batch(rows, capacity=CAPACITY)) == DOCS
    db.result("snapshot", "create", "base")
    db.result("branch", "create", "draft")
    for group in updates:
        assert len(db.batch(group, "--branch", "draft")) == len(group)
    assert db.result("verify")["latest_rev"] == DOCS * 2 + 64
    before = sha(path)
    views = ("snapshot:base", "branch:draft")
    query = "topic_0 reference_0"
    embedding = queries[0]["vector"]
    keys = [key(i * 29) for i in range(64)]
    with sdk.Session(path, library=lib, buffered=True) as s:
        def bench(name, call):
            if not args.only or name in args.only:
                measure(report, name, args.rounds, call)

        if args.only and "lexical_first" in args.only:
            def first():
                with sdk.Session(path, library=lib, buffered=True) as fresh:
                    return fresh.search(text=query)
            bench("lexical_first", first)
        bench("lexical", lambda: s.search(text=query))
        bench("lexical_unicode", lambda: s.search(text="\u0451\u0436 café"))
        bench("hybrid", lambda: s.search(text=query, vector=embedding))
        bench("vector", lambda: s.search(embedding))
        bench("eval_32", lambda: s.eval(queries, compare=views))
        distinct = [dict(q, vector=[1 if j == i else -1 for j in range(DIMS)]) for i, q in enumerate(queries)]
        if not args.only or "eval_distinct_32" in args.only:
            report["inputs"]["distinct"] = digest(canonical(distinct))
            bench("eval_distinct_32", lambda: s.eval(distinct, compare=views))
            report["distinct_ranking_sha256"] = check_suite(s, views, distinct)
        if not args.only or "eval_32" in args.only:
            report["ranking_sha256"] = check_suite(s, views, queries)
        bench("search_diff", lambda: s.search_diff(*views, text=query))
        bench("search_diff_same", lambda: s.search_diff("branch:main", views[0], text=query))
        bench("bisect", lambda: s.bisect(text=query, expect=key(0), top=3, branch="draft", max_steps=6))
        bench("diff", lambda: s.result("diff", "main", "draft"))
        bench("review", lambda: s.review("draft"))
        bench("merge_preview", lambda: s.merge("draft", preview=True))
        bench("session_get_64", lambda: [s.get(k).decode() for k in keys])
        bench("session_get_many", lambda: s.get_many(keys, branches=["main", "draft"], capacity=CAPACITY))
        bench("session_prefix", lambda: s.execute("scan", "--keys", "--prefix", "notes/000"))
        # Separate, opt-in controls for dense overlap and nonsequential
        # lookups. Keep the original suite and its comparison JSON stable.
        if args.only and set(args.only).intersection(SUPPLEMENT):
            dense = [dict(q, text=f"token{i} token36 token37 token38", vector=embedding)
                     for i, q in enumerate(queries)]
            contiguous = [key(i) for i in range(64)]
            shuffled = random.Random(SEED + 1).sample(keys, len(keys))
            report["inputs"]["supplement"] = digest(canonical([dense, contiguous, shuffled]))
            bench("eval_dense_32", lambda: s.eval(dense, compare=views))
            if "eval_dense_32" in args.only:
                report["dense_ranking_sha256"] = check_suite(s, views, dense)
            if "eval_dense_lexical_32" in args.only:
                lexical = [{k: v for k, v in q.items() if k != "vector"} for q in dense]
                report["inputs"]["dense_lexical"] = digest(canonical(lexical))
                bench("eval_dense_lexical_32", lambda: s.eval(lexical, compare=views))
                report["dense_lexical_ranking_sha256"] = check_suite(s, views, lexical)
            bench("hybrid_bisect", lambda: s.bisect(text=query, vector=embedding, expect=key(0),
                                                     top=3, branch="draft", max_steps=6))
            bench("session_get_many_dense", lambda: s.get_many(contiguous, branches=["main", "draft"], capacity=CAPACITY))
            bench("session_get_many_random", lambda: s.get_many(shuffled, branches=["main", "draft"], capacity=CAPACITY))
            bench("session_history_64", lambda: [s.execute("history", k).decode() for k in keys])
        for tool, count, label in (("blooddb_get", 8, "mcp_get_8"), ("blooddb_search", 4, "mcp_hybrid_4")):
            if label not in (args.only or ("mcp_get_8",)):
                continue
            engine = mcp.Engine("native", args.artifacts / "blooddb", lib)
            try:
                server = mcp.Server(engine, tmp, path.name)
                server.dispatch("initialize", {"protocolVersion": mcp.LEGACY[0]})

                def calls():
                    replies = []
                    for i in range(count):
                        arguments = ({"id": keys[i]} if tool == "blooddb_get"
                                     else {"text": queries[i]["text"], "vector": embedding})
                        result = server.dispatch("tools/call", {"name": tool, "arguments": arguments})
                        if result["isError"]:
                            raise RuntimeError(result)
                        replies.append(mcp.encode(result))
                    return replies

                # Stay within the actual server limit, including warmup.
                measure(report, label, min(args.rounds, 100 // count - 1), calls)
            finally:
                engine.close()
    assert before == sha(path)
    if args.only and {"eval_refreshed_32", "vector_mixed_dimensions"}.intersection(args.only):
        # Force recomputation of the second view's vector ranks. Keep the
        # original corpus and its measured results independent of this edit.
        edits = [dict(op="vector", id=key(i), vector=distinct[(i + 1) % QUERIES]["vector"]) for i in range(64)]
        report["inputs"]["refreshed"] = digest(canonical([edits, distinct]))
        assert len(db.batch(edits, "--branch", "draft", capacity=CAPACITY)) == 64
        assert db.result("verify")["latest_rev"] == DOCS * 2 + 128
        if "eval_refreshed_32" in args.only:
            before = sha(path)
            with sdk.Session(path, library=lib, buffered=True) as updated:
                measure(report, "eval_refreshed_32", args.rounds, lambda: updated.eval(distinct, compare=views))
                report["refreshed_ranking_sha256"] = check_suite(updated, views, distinct)
            assert before == sha(path)
        if "vector_mixed_dimensions" in args.only:
            # Exercise the skipped-vector validation path as well as a real
            # top-K with exact ties, on a fresh tip without scoped reloads.
            vector = [1, 0, 0]
            replacements = [dict(op="vector", id=key(i), vector=[(-1) ** i, 0, 0]) for i in reversed(range(32))]
            report["inputs"]["dimensions"] = digest(canonical([replacements, vector]))
            assert len(db.batch(replacements)) == 32
            assert db.result("verify")["latest_rev"] == DOCS * 2 + 160
            before = sha(path)
            with sdk.Session(path, library=lib, buffered=True) as mixed:
                answer = mixed.search(vector)
                assert (answer["scanned"], answer["skipped_dimensions"]) == (32, DOCS - 32)
                assert [h["id"] for h in answer["hits"]] == [key(i) for i in range(0, 20, 2)]
                assert all(h["score"] == 1 for h in answer["hits"])
                measure(report, "vector_mixed_dimensions", args.rounds, lambda: mixed.search(vector))
            assert before == sha(path)


def pending_history(tmp, report, args, sdk, lib):
    """Stress a single pending chain, with eleven known rank transitions."""
    path = tmp / "pending.bdb"
    edits = [(f"d/{i % 16}", {"body": "keyword here" if (i // 16) % 2 == 0 else "drop", "n": i})
             for i in range(192)]
    options = dict(text="keyword", expect="d/0", top=3, max_steps=len(edits))
    report["inputs"]["pending"] = digest(canonical([edits, options]))
    with sdk.Session(path, library=lib, buffered=True) as db:
        db.result("init", "--memory")
        for key_name, doc in edits:
            db.put(key_name, doc)
        assert db.result("verify")["latest_rev"] == len(edits)
        if "bisect_pending_192" in args.only:
            before = sha(path)
            result = db.bisect(**options)
            assert result["steps"] == len(edits) and result["culprit_rev"] == 177
            assert [(t["from_rev"], t["to_rev"], t["type"]) for t in result["transitions"]] == [
                (i, i + 1, "regressed" if i % 32 else "recovered") for i in range(16, 192, 16)]
            measure(report, "bisect_pending_192", args.rounds, lambda: db.bisect(**options))
            assert before == sha(path)
        if "session_snapshot_64" in args.only:
            db.result("snapshot", "create", "pin")
            replacement = {"body": "new active value", "n": 192}
            db.put("d/0", replacement)
            keys = [name for name, _ in edits[-64:]]
            expected = dict(edits)
            report["inputs"]["snapshot"] = digest(canonical([keys, replacement]))
            before = sha(path)

            def read_snapshot():
                return [json.loads(db.get(k, "--snapshot", "pin")) for k in keys]

            assert read_snapshot() == [expected[k] for k in keys]
            measure(report, "session_snapshot_64", args.rounds, read_snapshot)
            assert json.loads(db.get("d/0")) == replacement and before == sha(path)


def context_case(tmp, report, args, sdk, lib):
    """Compare equivalent answers at an immutable snapshot, with explicit dispatch counts."""
    path = tmp / "graph.bdb"
    db = sdk.Database(path, library=lib, buffered=True)
    db.result("init", "--memory")
    docs = [dict(op="put", id=key(i), doc={"topic": "launch" if i < 8 else "reference", "index": i})
            for i in range(1024)]
    links = [{"op": "edge", "from": key(i), "relation": "cites", "to": key(8 + i * 3 + j), "doc": {"order": j}}
             for i in range(8) for j in range(3)]
    report.update(docs=len(docs), queries=1, dimensions=0, history=0)
    report["inputs"]["graph"] = digest(canonical([docs, links]))
    writes = db.batch(docs + links, capacity=CAPACITY)
    assert len(writes) == len(docs) + len(links)
    revision = writes[-1]["rev"]
    db.result("snapshot", "create", "base")
    db.put(key(0), {"topic": "changed"})
    assert db.result("verify")["latest_rev"] == revision + 1
    before = sha(path)
    with sdk.Session(path, library=lib, buffered=True) as s:
        def compose():
            result = s.search(text="launch", snapshot="base", limit=8)
            hops = {hit["id"]: 0 for hit in result["hits"]}
            edges = []
            for hit in result["hits"]:
                for edge in s.edges(hit["id"], "--snapshot", "base", "--relation", "cites"):
                    edges.append(edge)
                    hops.setdefault(edge["to"], 1)
            nodes = []
            for name, hop in hops.items():
                row = s.result("get", name, "--snapshot", "base")
                nodes.append(dict(id=name, hop=hop, found=True, type="json", rev=row["rev"], doc=row["doc"]))
            return dict(commit=result["commit"], rev=revision, seeds=result["hits"], nodes=nodes,
                        edges=edges, truncated=False)

        def native():
            return s.context(text="launch", snapshot="base", limit=8, relation="cites", hops=1)

        expected = compose()
        assert (len(expected["seeds"]), len(expected["nodes"]), len(expected["edges"])) == (8, 32, 24)
        call = native if args.context == "native" else compose
        report["context"] = dict(mode=args.context, calls=1 if args.context == "native" else 41,
                                 seeds=8, nodes=32, edges=24, hops=1)
        measure(report, "context_one_hop", args.rounds, call)
        assert report["metrics"]["context_one_hop"]["sha256"] == digest(canonical(expected))
        if args.incoming:
            def incoming():
                return s.context(text="reference", snapshot="base", limit=8, relation="cites", direction="in")
            assert len(incoming()["edges"]) == 8
            measure(report, "context_incoming", args.rounds, incoming)
    assert before == sha(path)


def history(tmp, report, args, sdk, lib):
    path = tmp / "history.bdb"
    packed = tmp / "packed.bdb"
    db = sdk.Database(path, library=lib, buffered=True)
    edits = [dict(op="put", id=key(i % 1024), doc=dict(i=i, rev=i // 1024, value="item"))
             for i in range(HISTORY)]
    groups = [b"\n".join(map(canonical, edits[i:i+1024])) for i in range(0, HISTORY, 1024)]
    report["inputs"]["history"] = digest(b"\n".join(groups))

    def reset():
        path.unlink(missing_ok=True)
        db.result("init")

    def write():
        return b"".join(db.execute("batch", "--atomic", data=g, capacity=131072) for g in groups)

    def exported(client):
        return client.execute("export", "--format", "jsonl", "--all-revisions", capacity=CAPACITY)

    def check(raw):
        assert len(raw.splitlines()) == HISTORY and db.result("verify")["latest_rev"] == HISTORY
        rows = exported(db)
        for i, (row, edit) in enumerate(zip(rows.splitlines(), edits, strict=True), 1):
            assert json.loads(row) == dict(edit, rev=i)
        return raw + rows

    def compacted(result):
        result.pop("output")
        try:
            dest = sdk.Database(packed, library=lib)
            assert dest.result("verify")["latest_rev"] == HISTORY
            assert exported(dest) == exported(db)
            return canonical(result) + exported(dest)
        finally:
            packed.unlink(missing_ok=True)

    if not args.only or "history_batch" in args.only:
        measure(report, "history_batch", args.rounds, write, prepare=reset, finish=check)
    else:
        reset()
        check(write())
    if not args.only or "history_verify" in args.only:
        measure(report, "history_verify", args.rounds, lambda: db.result("verify"))
    if not args.only or "history_compact" in args.only:
        measure(report, "history_compact", args.rounds,
                lambda: db.result("compact", "--output", packed), finish=compacted)


def compare(report, baseline):
    for key in ("seed", "docs", "dimensions", "queries", "history", "platform", "python", "durability", "warmups"):
        if report[key] != baseline[key]:
            raise RuntimeError(f"Different benchmark setting {key}")
    for key in ("ranking_sha256", "distinct_ranking_sha256", "dense_ranking_sha256",
                "dense_lexical_ranking_sha256", "refreshed_ranking_sha256"):
        if key in report and report[key] != baseline[key]:
            raise RuntimeError("Single-query rankings changed")
    for group, value in report["inputs"].items():
        if baseline["inputs"][group] != value:
            raise RuntimeError(f"Different {group} corpus")
    for name, result in report["metrics"].items():
        original = baseline["metrics"][name]
        if original["sha256"] != result["sha256"]:
            raise RuntimeError(f"{name} output differs from baseline")
    for name, result in report["metrics"].items():
        print(f"{name:24s} {baseline['metrics'][name]['p50_ms'] / result['p50_ms']:.3f}x  SHA-256 OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=9)
    parser.add_argument("--artifacts", type=Path, default=BUILD, help="Build directory, optionally with frozen SDK and MCP modules")
    parser.add_argument("--out", type=Path, default=BUILD / "retrieval.json")
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--controls", type=Path, help="Include memory.json, session.json and get-many.json from existing runners")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--only", nargs="+", help="Run selected metric names")
    scope.add_argument("--supplement", action="store_true", help="Only dense, shuffled, hybrid, mixed-dimension and pending-history controls")
    scope.add_argument("--context", choices=("composed", "native"), help="Pinned graph workflow only")
    parser.add_argument("--incoming", action="store_true", help="Also time snapshot reverse traversal")
    args = parser.parse_args()
    if args.incoming and args.context != "native":
        parser.error("--incoming requires --context native")
    if args.supplement:
        args.only = SUPPLEMENT
    if not __debug__ or args.rounds < 1:
        parser.error("Use normal Python with assertions and positive rounds")
    args.artifacts = args.artifacts.resolve()
    sys.path[:0] = [str(args.artifacts), str(ROOT / "bindings/python"), str(ROOT / "mcp")]
    import blooddb as sdk
    import blooddb_mcp as mcp
    lib = args.artifacts / ("libblooddb.dylib" if sys.platform == "darwin" else "libblooddb.so")
    report = dict(seed=SEED, docs=DOCS, dimensions=DIMS, queries=QUERIES, history=HISTORY,
                  platform=platform.platform(), python=platform.python_version(), library_sha256=sha(lib),
                  cli=subprocess.check_output([args.artifacts / "blooddb", "--version"], text=True).strip(),
                  cli_sha256=sha(args.artifacts / "blooddb"), sdk_sha256=sha(Path(sdk.__file__)),
                  mcp_sha256=sha(Path(mcp.__file__)), mcp_tools_sha256=sha(Path(sys.modules["blooddb_tools"].__file__)),
                  checkout=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  durability="buffered writes", warmups=1, inputs={}, metrics={})
    with tempfile.TemporaryDirectory(dir=BUILD) as folder:
        if args.context:
            context_case(Path(folder), report, args, sdk, lib)
        else:
            if not args.only or any(not name.startswith("history_") and name not in PENDING for name in args.only):
                retrieval(Path(folder), report, args, sdk, mcp, lib)
            if args.only and set(args.only).intersection(PENDING):
                pending_history(Path(folder), report, args, sdk, lib)
            if not args.only or any(name.startswith("history_") for name in args.only):
                history(Path(folder), report, args, sdk, lib)
    if args.only and set(args.only) != set(report["metrics"]):
        parser.error(f"Unknown metrics {set(args.only) - set(report['metrics'])}")
    if args.controls:
        controls = {k: json.loads((args.controls / (k + ".json")).read_text())
                    for k in ("memory", "session", "get-many")}
        for key in ("memory", "get-many"):
            if controls[key]["host"]["sha256"] != report["cli_sha256"]:
                raise RuntimeError(f"The {key} control used a different CLI")
        for key in ("library_sha256", "sdk_sha256"):
            if key in controls["session"] and controls["session"][key] != report[key]:
                raise RuntimeError(f"The session control used a different artifact ({key})")
        m = controls["memory"]
        report["inputs"]["memory"] = m["shuffled_f32le_sha256"]
        report["metrics"]["cli_vector_10k"] = dict(**m["search"], sha256=digest(canonical(m["reference"])))
        for case in controls["get-many"]["cases"]:
            for name, result in case["results"].items():
                label = f'cli_{name}_{case["branches"]}'
                report["metrics"][label] = dict(**result, sha256=case["normalized_sha256"])
        c = controls["session"]
        for name in ("one_shot_reads", "session_reads", "one_shot_mixed", "session_mixed"):
            answer = c["mixed_sha256" if name.endswith("mixed") else "read_sha256"]
            report["metrics"][name] = dict(**distribution([v * 1000 for v in c[name]["samples_s"]]), sha256=answer)
        report["controls"] = controls
    if args.compare:
        baseline = json.loads(args.compare.read_text())
        if args.controls and "controls" in baseline:
            for runner in ("memory", "get-many"):
                for key in ("cpu", "ram", "macos", "arch", "blood"):
                    if controls[runner]["host"][key] != baseline["controls"][runner]["host"][key]:
                        raise RuntimeError(f"Different {runner} host property {key}")
            for key in ("keys", "durability", "all_mixed_rounds_sha256"):
                if key in baseline["controls"]["session"] and controls["session"][key] != baseline["controls"]["session"][key]:
                    raise RuntimeError(f"Different session workload or answers ({key})")
        if not args.only and args.controls and set(report["metrics"]) != set(baseline["metrics"]):
            raise RuntimeError("Different benchmark set")
        compare(report, baseline)
    args.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
