"""Local warm stdio latency, including request write and response read."""
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build/blooddb"
SERVERS = {"binary": [BIN, "mcp"], "python": [sys.executable, "-B", ROOT / "mcp/blooddb_mcp.py",
                                             "--backend", "native"]}
CALLS = {"get": {"id": "note/20"}, "search": {"text": "orchard", "limit": 5},
         "context": {"text": "orchard", "direction": "in", "hops": 1, "limit": 3}}


def measure(argv, db, tool, args):
    with subprocess.Popen([*argv, "--db", db], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
        def exchange(i, method, params):
            payload = json.dumps(dict(jsonrpc="2.0", id=i, method=method, params=params)).encode() + b"\n"
            start = perf_counter_ns()
            p.stdin.write(payload)
            p.stdin.flush()
            raw = p.stdout.readline()
            elapsed = (perf_counter_ns() - start) / 1000
            reply = json.loads(raw)
            assert reply["id"] == i and "result" in reply, reply
            return elapsed, reply["result"]

        exchange(0, "initialize", {"protocolVersion": "2025-11-25"})
        samples = []
        digest = sha256()
        for i in range(1, 91):
            us, result = exchange(i, "tools/call", {"name": "blooddb_" + tool, "arguments": args})
            assert not result["isError"], result
            if i > 10:
                samples.append(us)
                digest.update(json.dumps(result["structuredContent"], sort_keys=True).encode())
        p.stdin.close()
        assert p.wait(timeout=10) == 0
    return dict(median_us=median(samples), p95_us=sorted(samples)[75], sha256=digest.hexdigest())


def main():
    if not __debug__:
        raise RuntimeError("Enable assertions for result checks")
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "notes.bdb"
        subprocess.check_output([BIN, "init", db, "--memory"])
        edits = [dict(op="put", id=f"note/{i}", text=f"orchard harvest {i}") for i in range(512)]
        edits += [{"op": "edge", "from": f"note/{i}", "relation": "links", "to": "note/0"}
                  for i in range(1, 9)]
        subprocess.check_output([BIN, "batch", db, "--atomic"], input="\n".join(map(json.dumps, edits)).encode())
        for tool, args in CALLS.items():
            timings = {name: measure(argv, db, tool, args) for name, argv in SERVERS.items()}
            assert timings["binary"]["sha256"] == timings["python"]["sha256"]
            print(json.dumps({tool: timings}))


if __name__ == "__main__":
    main()
