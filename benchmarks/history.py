"""Measure Linux CLI peak RSS on equivalent indexed and plain branch views."""
import json
import random
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

from run_branch_space import Edit, batch, check_view, run
from run_get_many import digest
from run_v4 import BINARY, BUILD, sha

SEED = 42
ROUNDS = 10
EXPORT = ("export", "--format", "jsonl", "--all-revisions")


def measure(db: Path, args: tuple[str, ...], expected: list[dict[str, object]]) -> list[int]:
    command = [BUILD / "peak", BINARY, "--durability", "buffered", args[0], db, *args[1:], "--branch", "w0"]
    target = digest(expected)
    samples: list[int] = []
    for _ in range(ROUNDS + 1):
        child = subprocess.run(command, capture_output=True, check=True, timeout=60)
        rows = list(map(json.loads, child.stdout.splitlines()))
        assert rows == expected and digest(rows) == target, args
        peak = int(child.stderr)
        assert peak > 0, (args, peak)
        samples.append(peak)
    return samples[1:]


def profile(width: int, indexed: bool) -> dict[str, str]:
    rng = random.Random(SEED)
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        db = Path(tmp) / "history.bdb"
        run(db, "init")
        keys = [f"k{i:04}" for i in range(2048)]
        seed = [Edit(k, i) for i, k in enumerate(keys, 1)]
        batch(db, "main", seed)
        if indexed:
            run(db, "index", "create", "--field", "state")
        run(db, "snapshot", "create", "base")
        history = {f"w{i}": seed.copy() for i in range(4)}
        for name in history:
            run(db, "branch", "create", name)
        rev = len(seed)
        for i in range(128):
            name = f"w{i % 4}"
            chunk = [Edit(k, rev + j) for j, k in enumerate(rng.sample(keys[:width], 128), 1)]
            batch(db, name, chunk)
            history[name].extend(chunk)
            rev += len(chunk)
        info = json.loads(run(db, "verify"))
        assert info["ok"] and info["latest_rev"] == rev
        check_view(db, seed, "--snapshot", "base")
        for name, edits in history.items():
            check_view(db, edits, "--branch", name)

        branch = history["w0"]
        latest = {e.key: e for e in branch}
        revisions = [{**e.put(), "rev": e.rev} for e in branch]
        prefix = [row for row, edit in zip(revisions, branch) if edit.key.startswith("k00")]
        scan = [{"id": k, "rev": latest[k].rev, "doc": latest[k].put()["doc"]} for k in keys]
        signatures: dict[str, str] = {}
        for args, expected in [(EXPORT, revisions), ((*EXPORT, "--prefix", "k00"), prefix), (("scan",), scan)]:
            samples = measure(db, args, expected)
            label = " ".join(args)
            signatures[label] = digest(expected)
            print(json.dumps({
                "seed": SEED, "pool": width, "indexed": indexed, "operation": label,
                "rows": len(expected), "sha256": signatures[label], "cli_sha256": sha(BINARY),
                "rss_kib": samples, "median_kib": statistics.median(samples),
                "file_bytes": db.stat().st_size, "revisions": rev,
            }))
        return signatures


if __name__ == "__main__":
    if not __debug__ or sys.platform != "linux":
        raise SystemExit("Run on Linux with Python assertions enabled")
    for pool in (128, 2048):
        plain = profile(pool, False)
        indexed = profile(pool, True)
        assert plain == indexed, pool
