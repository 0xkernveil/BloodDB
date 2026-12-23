"""A local review workflow with synthetic embeddings. Uses disposable files."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

BIN = Path(os.environ.get("BLOODDB_BIN", Path(__file__).resolve().parents[1]/"build/blooddb")).resolve()


def example(root):
    db = root / "notes.bdb"

    def run(op, *args, data=b"", path=db):
        raw = subprocess.check_output([BIN, op, path, *map(str, args)], input=data)
        return json.loads(raw)

    def commit(*rows, branch="main"):
        data = b"".join(json.dumps(r).encode()+b"\n" for r in rows)
        raw = subprocess.check_output([BIN, "batch", db, "--atomic", "--branch", branch], input=data)
        return [json.loads(row) for row in raw.splitlines()]

    run("init", "--memory")
    commit({"op": "put", "id": "guide", "doc": {"state": "draft", "language": "en"}},
           {"op": "put", "id": "faq", "text": "How to save local changes"},
           {"op": "vector", "id": "guide", "vector": [1, 0, 0]},
           {"op": "vector", "id": "faq", "vector": [0, 1, 0]})
    run("snapshot", "create", "before")
    run("branch", "create", "writer", "--snapshot", "before")
    commit({"op": "put", "id": "guide", "doc": {"state": "review", "language": "en"}},
           {"op": "vector", "id": "guide", "vector": [0.1, 0.9, 0]},
           {"op": "edge", "from": "guide", "relation": "links", "to": "faq"}, branch="writer")
    run("put", "guide", '{"state":"draft","language":"fr"}')
    print("Changes on the writer branch", [c["id"] for c in run("diff", "snapshot:before", "writer")["changes"]])
    preview = run("merge", "writer", "--dry-run")
    assert [c["id"] for c in preview["conflicts"]] == ["guide"]
    print("Conflicting document", preview["conflicts"][0]["id"])
    merged = run("merge", "writer", "--json-fields", "--if-head", preview["ours"],
                 "--if-source", preview["theirs"])
    print("Published commit", merged["commit"])
    doc = run("get", "guide")["doc"]
    assert doc == {"state": "review", "language": "fr"}
    print("Reconciled fields", doc)
    assert run("edge", "list", "guide")["to"] == "faq"
    for label, selection in [("before", ["--snapshot", "before"]), ("after", [])]:
        hits = run("vector", "search", "[0,1,0]", *selection)["hits"]
        print(label, [(h["id"], round(h["score"], 3)) for h in hits])
        assert hits[1]["score"] == 0 if label == "before" else hits[1]["score"] > 0.9
    archive, copy = root / "transfer", root / "copy.bdb"
    run("dump", "--output", archive)
    run("load", archive, path=copy)
    assert copy.read_bytes() == db.read_bytes()
    print("Verified restored database", run("verify", path=copy))


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        example(Path(temp))
