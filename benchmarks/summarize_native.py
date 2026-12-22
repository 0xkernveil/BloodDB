#!/usr/bin/env python3
"""Summarize complete G3 runs. Input is raw JSON, never hand-edited timings."""
import csv
import json
from pathlib import Path
from statistics import median

OUT = Path(__file__).resolve().parent / "results"
MIB = 1024**2


def read(name):
    data = json.loads((OUT / f"native_{name}.json").read_text())
    if data["phase"] != name:
        raise ValueError(f"Unexpected phase {name}")
    return data


def main():
    standard, scaling, opening = (read(p) for p in ("standard", "scale", "open"))
    meta = standard["meta"]
    for phase in (scaling, opening):
        for key in ("inputs", "sources", "binary_sha256", "compiler", "cpu", "sqlite_cli",
                    "sqlite_python", "python", "macos", "filesystem", "clang"):
            if phase["meta"][key] != meta[key]:
                raise ValueError(f"Mixed runs for {key}")
    samples = standard["samples"]
    if (len(samples) != 5 or len(scaling["samples"]) != 14
            or set(opening["by_mib"]) != {"1", "10", "100", "1000"}):
        raise ValueError("Incomplete G3 results")
    if set(standard["sqlite_python"]) != {"text", "jsonb"}:
        raise ValueError("Both TEXT and JSONB must be present")
    for run in samples:
        for comparison in standard["sqlite_python"].values():
            pairs = ((run["b2"]["sha256"], comparison["docs"]["b2_output_sha256"]),
                     (run["b2"]["sha256"], run["jsonl"]["b2_scan_project"]["output_sha256"]),
                     (run["b3_batch"]["sha256"], comparison["docs"]["b3_output_sha256"]),
                     (run["b3_batch"]["sha256"], run["sqlite_c_b3"]["sha256"]),
                     (run["history_batch"]["sha256"], comparison["history"]["history_output_sha256"]),
                     (run["get_rev_batch"]["sha256"], comparison["history"]["get_rev_output_sha256"]))
            if any(a != b for a, b in pairs):
                raise ValueError("Inconsistent normalized result digests")
        if any(run[key]["rows"] != 100000 for key in ("b1", "b4", "sqlite_c_docs", "sqlite_c_history")):
            raise ValueError("Incomplete 100k input")
    text = []
    summary = []
    emit = text.append

    def stat(group, name, values, *, spread=False, digits=2):
        data = list(values)
        lo, mid, hi = min(data), median(data), max(data)
        summary.append((group, name, len(data), lo, mid, hi))
        fmt = f",.{digits}f"
        return f"{mid:{fmt}} [{lo:{fmt}}–{hi:{fmt}}]" if spread else f"{mid:{fmt}}"

    emit("# BloodDB v0.1 · native measurements on Apple Silicon\n")
    emit(f"{meta['utc'][:10]} UTC · {meta['cpu']} · {meta['memory_bytes']/MIB/1024:.0f} GiB · "
         f"macOS {meta['macos']} {meta['arch']} · {meta['filesystem']} · {meta['compiler']} · "
         f"SQLite CLI {meta['sqlite_cli'].split()[0]} · Python {meta['python']} "
         f"with SQLite {meta['sqlite_python']}.\n")
    emit("Reproduce with `make benchmark`. See the [method](../../docs/benchmark-methodology.md) "
         "and raw [100k profiles](native_standard.json), [sync matrix](native_scale.json), "
         "[open and CLI](native_open.json) and [summary CSV](native_summary.csv). "
         "All profiles use one worker with unflushed caches. Each configuration discards one "
         "warmup. Ranges give minimum and maximum around the median. Timings are local "
         "observations on a fanless machine and may vary with system load and temperature.\n")
    emit("## B1 and B4 · 100,000 documents or mutations\n")
    emit("Five timed runs. BloodDB opens an empty initialized log. SQLite C creates a WAL "
         "database with one indexed history table. Both include process overhead and close. "
         "Only the BloodDB mutation run writes a response for every operation. "
         "SQLite groups 1,000 writes per transaction. BloodDB commits independently. "
         "These counters describe the full workflows with different validation and "
         "transaction costs.\n")
    emit("| Input and writer | Seconds | Rows/s | Input MiB/s | Peak MiB | Active / closed MiB |")
    emit("|---|---:|---:|---:|---:|---:|")
    for key, label in (("b1", "Docs · BloodDB import, buffered"),
                       ("sqlite_c_docs", "Docs · SQLite C JSONB, OFF"),
                       ("b4", "History · BloodDB batch, buffered"),
                       ("sqlite_c_history", "History · SQLite C JSONB, OFF")):
        rows = [s[key] for s in samples]
        nbytes = (samples[0]["jsonl"]["b1_validate_copy"]["input_bytes"]
                  if key in ("b1", "sqlite_c_docs") else standard["history_input_bytes"])
        seconds = stat(key, "wall_s", (r["wall_s"] for r in rows), spread=True, digits=3)
        rate = stat(key, "rows_per_s", (r["rows"]/r["wall_s"] for r in rows), digits=0)
        speed = stat(key, "input_mib_per_s", (nbytes/MIB/r["wall_s"] for r in rows))
        rss = stat(key, "peak_mib", (r["peak_bytes"]/MIB for r in rows))
        active = stat(key, "active_mib", (r.get("active", r["closed"])/MIB for r in rows))
        closed = stat(key, "closed_mib", (r["closed"]/MIB for r in rows))
        emit(f"| {label} | {seconds} | {rate} | {speed} | {rss} | {active} / {closed} |")
    emit("\nB4 contains 10,000 IDs with ten versions each, including 4,441 tombstones. "
         "Normalized full logs matched between the BloodDB CLI and native SQLite for both inputs.\n")

    emit("## B2 · scan and project, with Python automation costs\n")
    emit("Scan and SHA-256 over 100,000 live rows in ID order. BloodDB performs a full "
         "CLI reopen and export, then Python projects three fields. SQLite projects in SQL. "
         "JSONL scans and sorts in Python. Python write timings use the existing baseline "
         "workers and exclude database setup. Plain JSONL has no versioned history.\n")
    emit("| Workflow | B2 projection, seconds | B1 Python import, seconds | B4 Python writes, seconds |")
    emit("|---|---:|---:|---:|")
    b2 = stat("b2", "wall_s", (s["b2"]["wall_s"] for s in samples), spread=True, digits=3)
    emit(f"| BloodDB CLI + Python | {b2} | — | — |")
    j1 = stat("jsonl", "copy_s", (s["jsonl"]["b1_validate_copy"]["elapsed_s"] for s in samples), spread=True, digits=3)
    j2 = stat("jsonl", "project_s", (s["jsonl"]["b2_scan_project"]["elapsed_s"] for s in samples), spread=True, digits=3)
    emit(f"| Python JSONL | {j2} | {j1} | — |")

    def interval(r):
        return f"{r['median']:.3f} [{r['min']:.3f}–{r['max']:.3f}]"

    for fmt, py in standard["sqlite_python"].items():
        d, h = py["docs"], py["history"]
        emit(f"| Python SQLite {fmt.upper()}, OFF | {interval(d['b2_scan_s'])} | "
             f"{interval(d['b1_import_s'])} | {interval(h['write_elapsed_s'])} |")
    emit("\n## B3 and B4 · steady-state reads\n")
    emit("Microseconds per query. Each cell is the median of five per-run percentiles, "
         "with 1,000 queries per workload per run. BloodDB engine timing ends at a verified "
         "frame. SQLite C obtains JSON text in a prepared read transaction. Batch includes "
         "the round trip through two pipes. Python SQLite includes execute and fetch. "
         "Each handle is already open. The C timer on this Mac returned whole microseconds "
         "for the reported percentiles. Treat sub-microsecond comparisons cautiously.\n")
    emit("| Operation | p50 | p95 | p99 |")
    emit("|---|---:|---:|---:|")
    for key, label in (("b3_engine_us", "Get · BloodDB engine"),
                       ("sqlite_c_b3", "Get · SQLite C JSONB"),
                       ("b3_batch", "Get · BloodDB batch"),
                       ("history_batch", "History · BloodDB batch"),
                       ("get_rev_batch", "As of revision · BloodDB batch")):
        rows = [s[key] if key == "b3_engine_us" else s[key]["us"] for s in samples]
        times = [stat(key, k+"_us", (r[k] for r in rows)) for k in ("p50", "p95", "p99")]
        emit(f"| {label} | " + " | ".join(times) + " |")
    for fmt, py in standard["sqlite_python"].items():
        for label, key, prefix in (("Get", "docs", "b3"), ("History", "history", "history"),
                                   ("As of revision", "history", "get_rev")):
            suffix = "_us_median" if prefix == "b3" else "_us"
            times = [f"{py[key][prefix+'_'+k+suffix]:.2f}" for k in ("p50", "p95", "p99")]
            emit(f"| {label} · Python SQLite {fmt.upper()} | " + " | ".join(times) + " |")
    scan = stat("jsonl", "linear_lookup_p50_ms", (s["jsonl"]["b3_linear_scan_sample"]["p50_ms"] for s in samples))
    replay = stat("b6", "standard_open_ms", (s["b6_open_ms"] for s in samples), spread=True)
    emit(f"\nThe unindexed Python JSONL sample took {scan} **ms** per full scan at p50 "
         f"(25 lookups). BloodDB's 100k-file open alone took {replay} ms. "
         "All normalized query digests matched across the comparable profiles.\n")

    emit("## B5 · 10,000 documents, ten rounds per setting\n")
    emit("Wall time includes import or prepared C insert workload, process costs and close. "
         "Stable requests a full sync per record with possible fsync fallback. FULL_FULLFSYNC "
         "requests SQLite WAL FULL plus fullfsync. Neither proves physical power-loss safety. "
         "Buffered, OFF and NORMAL offer different guarantees. Larger SQLite transactions "
         "change both acknowledgement granularity and atomicity.\n")
    emit("| Writer / mode / records per commit | Seconds | Rows/s | Amortized ms/commit |")
    emit("|---|---:|---:|---:|")
    for key in sorted(scaling["samples"], key=lambda k: (k.rsplit("/", 1)[0], int(k.split("/")[-1]))):
        rows = scaling["samples"][key]
        if len(rows) != 10 or any(r["rows"] != 10000 for r in rows):
            raise ValueError(key)
        group = int(key.split("/")[-1])
        seconds = stat(key, "wall_s", (r["wall_s"] for r in rows), spread=True, digits=3)
        rate = stat(key, "rows_per_s", (r["rows"]/r["wall_s"] for r in rows), digits=0)
        avg = stat(key, "ms_per_commit", (1000*group*r["wall_s"]/r["rows"] for r in rows), digits=4)
        emit(f"| {key} | {seconds} | {rate} | {avg} |")

    emit("\n## B6 · one process per command\n")
    emit("Milliseconds, ten rounds at each initial log size. Both systems receive the same "
         "documents. Each round adds one small buffered record. BloodDB verifies all frames "
         "and JSON on open. SQLite reads the schema in a transaction. The end-to-end columns "
         "are separate fresh CLI invocations including startup and output. RSS is measured "
         "in isolated open helpers.\n")
    emit("| Initial MiB | System | Open | CLI get | CLI put | Open peak MiB | Active / closed MiB |")
    emit("|---:|---|---:|---:|---:|---:|---:|")
    for size, info in opening["by_mib"].items():
        rows = info["samples"]
        if len(rows) != 10:
            raise ValueError(size)
        for label, prefix, op in (("BloodDB", "blood_", ""), ("SQLite", "sqlite_", "sqlite_")):
            group = f"open/{label}/{size}"
            times = [stat(group, k, (r[k] for r in rows), spread=True)
                     for k in (op+"open_ms", prefix+"get_ms", prefix+"put_ms")]
            peak = stat(group, "peak_mib", (r[op+"open_peak_bytes"]/MIB for r in rows))
            closed = info[prefix+"bytes"] / MIB
            active = info.get(prefix+"active", info[prefix+"bytes"]) / MIB
            emit(f"| {size} | {label} | " + " | ".join(times) + f" | {peak} | {active:.2f} / {closed:.2f} |")
    largest = opening["by_mib"]["1000"]["samples"]
    get_ms = median(row["blood_get_ms"] for row in largest)
    open_ms = median(row["open_ms"] for row in largest)
    emit(f"\nThe 1,000 MiB test took {get_ms:.1f} ms for a standalone get and {open_ms:.1f} ms "
         "for the separately measured open. The 4 KiB test uses simple padded documents. "
         "The 100k corpus has many more keys per MiB and a different JSON shape. "
         "Costs per MiB need not transfer between these workloads.\n")
    emit("For repeated requests, keep one batch process open. The cost of revalidating "
         "the entire log on every command motivates the proposed v0.2 checkpoint. "
         "Use the full history and restore workflow to evaluate v0.1. No general "
         "speed or durability advantage follows from these results.\n")
    emit("## B7 · recovery\n")
    emit("Run `make test` separately. See the [fault matrix and limits](../../docs/durability.md). "
         "Process termination and simulated disk crashes do not test physical power loss. "
         "B8 requires a secondary index and is outside v0.1.")
    (OUT / "native_summary.md").write_text("\n".join(text) + "\n")
    with (OUT / "native_summary.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["profile", "metric", "runs", "min", "median", "max"])
        writer.writerows(summary)


if __name__ == "__main__":
    main()
