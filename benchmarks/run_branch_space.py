"""Compare format 2 file lengths under fixed edits, not write throughput."""
from __future__ import annotations

import json
import random
import tempfile
from pathlib import Path
from typing import NamedTuple, TypedDict

from run_get_many import digest
from run_v4 import BINARY, BUILD, checked, sha

SEED = 42
KEYS = 1024
GROUPS = 256
BATCH = 64
BRANCHES = 16


class Measurement(TypedDict):
    branches: int
    indexed: bool
    bytes: list[int]
    growth_per_edit: float
    packed_bytes: int
    pages: list[int]


class Edit(NamedTuple):
    key: str
    rev: int

    def put(self) -> dict[str, object]:
        return {"op": "put", "id": self.key, "doc": {"state": self.rev % 7, "value": self.rev}}


def workload() -> list[Edit]:
    rng = random.Random(SEED)
    keys = [f"k{i:04}" for i in range(KEYS)]
    # Distinct keys within each atomic group, repeated updates across groups.
    stream = keys + [k for _ in range(GROUPS) for k in rng.sample(keys, BATCH)]
    return [Edit(k, rev) for rev, k in enumerate(stream, 1)]


def run(path: Path, command: str, *args: str, data: bytes = b"") -> bytes:
    return checked([BINARY, "--durability", "buffered", command, path, *args], input=data, timeout=60)


def batch(path: Path, branch: str, edits: list[Edit]) -> None:
    data = b"".join(json.dumps(e.put(), separators=(",", ":")).encode() + b"\n" for e in edits)
    raw = run(path, "batch", "--atomic", "--branch", branch, data=data)
    assert list(map(json.loads, raw.splitlines())) == [
        {"id": e.key, "rev": e.rev, "op": "put"} for e in edits
    ]


def check_view(path: Path, history: list[Edit], *view: str) -> None:
    raw = run(path, "export", "--format", "jsonl", "--all-revisions", *view)
    expected = digest({**e.put(), "rev": e.rev} for e in history)
    assert digest(map(json.loads, raw.splitlines())) == expected, view
    latest = {e.key: e for e in history}
    rows = [{"id": k, "rev": latest[k].rev, "doc": latest[k].put()["doc"]} for k in sorted(latest)]
    assert digest(map(json.loads, run(path, "scan", *view).splitlines())) == digest(rows), view


def profile(edits: list[Edit], count: int, indexed: bool) -> Measurement:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "source.bdb"
        packed = Path(folder) / "packed.bdb"
        run(path, "init")
        initial = edits[:KEYS]
        batch(path, "main", initial)
        if indexed:
            run(path, "index", "create", "--field", "state")
        run(path, "snapshot", "create", "base")
        names = ["main"] + [f"w{i:03}" for i in range(1, count)]
        for name in names[1:]:
            run(path, "branch", "create", name)
        history = {name: initial.copy() for name in names}
        sizes = [path.stat().st_size]
        for group in range(GROUPS):
            name = names[group % count]
            offset = KEYS + group * BATCH
            chunk = edits[offset:offset + BATCH]
            batch(path, name, chunk)
            history[name].extend(chunk)
            if (group + 1) % (GROUPS // 4) == 0:
                sizes.append(path.stat().st_size)

        # Full retention. Commit IDs may change, but row revisions must not.
        run(path, "compact", "--output", str(packed))
        pages = []
        for db in (path, packed):
            info = json.loads(run(db, "verify"))
            assert info["ok"] and info["latest_rev"] == len(edits) and info["bytes"] == db.stat().st_size
            pages.append(info["pages"])
            status = json.loads(run(db, "status"))
            assert status["index_field"] == ("state" if indexed else "") and status["retained_from"] == 0
            heads = json.loads(run(db, "branch", "list"))["branches"]
            assert {b["name"]: b["rev"] for b in heads} == {n: history[n][-1].rev for n in names}
            snapshots = json.loads(run(db, "snapshot", "list"))["snapshots"]
            assert [(s["name"], s["rev"]) for s in snapshots] == [("base", KEYS)]
            check_view(db, initial, "--snapshot", "base")
            for name in names:
                check_view(db, history[name], "--branch", name)
        assert path.stat().st_size == sizes[-1]
        return {"branches": count, "indexed": indexed, "bytes": sizes,
                "growth_per_edit": (sizes[-1] - sizes[0]) / (GROUPS * BATCH),
                "packed_bytes": packed.stat().st_size, "pages": pages}


def main() -> None:
    if not __debug__:
        raise SystemExit("Run Python with assertions enabled")
    edits = workload()
    cases = [profile(edits, count, indexed) for count in (1, BRANCHES) for indexed in (False, True)]
    report = {"cli": checked([BINARY, "--version"]).decode().strip(), "cli_sha256": sha(BINARY),
              "seed": SEED, "keys": KEYS, "groups": GROUPS, "batch": BATCH,
              "puts_sha256": digest(e.put() for e in edits), "cases": cases}
    output = BUILD / "branch-space.json"
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
