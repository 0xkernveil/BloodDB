"""Check format 2 exchange between two trusted BloodDB CLI builds, in both directions."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path


def call(cli: Path, db: Path, command: str, *args: str | Path) -> dict:
    raw = subprocess.check_output([cli, command, db, *args], timeout=30)
    return json.loads(raw)


def check_views(cli: Path, db: Path) -> None:
    # Compaction can renumber commits. Compare row revisions and named views instead.
    info = call(cli, db, "verify")
    assert info["ok"] and info["format"] == 2 and info["latest_rev"] == 5, info
    branches = call(cli, db, "branch", "list")["branches"]
    assert sorted((b["name"], b["rev"]) for b in branches) == [("draft", 4), ("main", 5)], branches
    snapshots = call(cli, db, "snapshot", "list")["snapshots"]
    assert [(s["name"], s["rev"]) for s in snapshots] == [("base", 3)], snapshots

    for flag, name, rev, title in (("--snapshot", "base", 1, "original"),
                                   ("--branch", "draft", 4, "draft"),
                                   ("--branch", "main", 5, "main")):
        note = call(cli, db, "get", "note", flag, name)
        assert note == {"id": "note", "rev": rev, "doc": {"title": title}}, (name, note)
        vector = call(cli, db, "vector", "get", "note", flag, name)
        assert vector == {"id": "note", "rev": 2, "dimensions": 2, "vector": [1, 0]}, (name, vector)
        edge = call(cli, db, "edge", "list", "note", flag, name)
        assert edge == {"from": "note", "relation": "links", "to": "other",
                        "rev": 3, "properties": {}}, (name, edge)


def exchange(writer: Path, reader: Path, root: Path) -> None:
    source = root / "source.bdb"
    archive = root / "history.dump"
    restored = root / "restored.bdb"
    packed = root / "packed.bdb"
    call(writer, source, "init", "--memory")
    call(writer, source, "put", "note", '{"title":"original"}')
    call(writer, source, "vector", "put", "note", "[1,0]")
    call(writer, source, "edge", "add", "note", "links", "other")
    call(writer, source, "snapshot", "create", "base")
    call(writer, source, "branch", "create", "draft")
    call(writer, source, "put", "note", '{"title":"draft"}', "--branch", "draft")
    call(reader, source, "put", "note", '{"title":"main"}', "--branch", "main")

    before = source.read_bytes()
    call(writer, source, "dump", "--output", archive)
    call(reader, restored, "load", archive)
    assert restored.read_bytes() == before, "dump/load changed the file"
    call(reader, restored, "compact", "--output", packed)
    for db in (source, restored, packed):
        for cli in (writer, reader):
            try:
                check_views(cli, db)
            except AssertionError as exc:
                raise AssertionError(f"{cli} reading {db.name}: {exc}") from exc
    assert source.read_bytes() == restored.read_bytes() == before, "input file changed"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("run Python with assertions enabled")
    first, second = args.first.resolve(), args.second.resolve()
    versions = {}
    for cli in (first, second):
        version = subprocess.check_output([cli, "--version"], text=True, timeout=10).strip()
        if not version.startswith("blooddb "):
            parser.error(f"unexpected version from {cli}: {version!r}")
        versions[cli] = version
    if len(set(versions.values())) != 2:
        parser.error("supply two different BloodDB versions")
    for writer, reader in ((first, second), (second, first)):
        with tempfile.TemporaryDirectory() as directory:
            print(f"{versions[writer]} -> {versions[reader]}", flush=True)
            exchange(writer, reader, Path(directory))
            print("PASS dump/load, compaction and both readers")


if __name__ == "__main__":
    main()
