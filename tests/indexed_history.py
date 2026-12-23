"""Exercise multi-level primary and scalar indexes across a fork and repack."""
import json
from pathlib import Path
import random
import subprocess
import tempfile

from native import BIN, lines, records


def exercise(root):
    rng = random.Random(137)
    path = root / "indexed.bdb"

    def run(op, *args, data=b""):
        proc = subprocess.run([BIN, "--durability", "buffered", op, path, *args],
                              input=data, capture_output=True, timeout=60)
        assert not proc.returncode, (op, args, proc.returncode, proc.stderr[:600])
        return proc.stdout

    def atomic(ops, branch):
        replies = records(run("batch", "--atomic", "--branch", branch, data=lines(ops)))
        assert [x["id"] for x in replies] == [x["id"] for x in ops]

    # Different byte lengths force uneven splits. Python's True == 1, so
    # compare the JSON types via tokens when computing the reference set.
    keys = ["x" * (i % 244) + f"/雪/{i:05}" for i in range(8192)]
    rng.shuffle(keys)
    tokens = [None, "雪", True, 1, "1", False, "open", "done", 2, 3, "x" * 86]

    def doc(t):
        return {"state": tokens[t % len(tokens)], "value": t}

    def check_view(expected, *selector):
        seen = {row["id"]: row["doc"] for row in records(run("scan", *selector))}
        assert list(seen) == sorted(expected) and seen == expected
        for token in tokens:
            match = json.dumps(token)
            result = records(run("find", "--field", "state", "--eq", match, *selector))
            wanted = sorted(k for k in expected if json.dumps(expected[k]["state"]) == match)
            assert [v["id"] for v in result] == wanted
            for v in result:
                assert v["doc"] == expected[v["id"]]

    run("init")
    base = {k: doc(i) for i, k in enumerate(keys)}
    atomic([dict(op="put", id=k, doc=v) for k, v in base.items()], "main")
    run("index", "create", "--field", "state")
    run("snapshot", "create", "base")
    run("branch", "create", "worker")

    views = {}
    branches = ("worker", "main")
    for i, branch in enumerate(branches):
        state = views[branch] = base.copy()
        local_keys = keys[i::2]
        for group in range(8):
            ops = []
            for j in range(879):
                key = rng.choice(local_keys)
                if rng.random() < 0.45 and key in state:
                    del state[key]
                    ops.append(dict(op="delete", id=key))
                else:
                    state[key] = doc(10000 + 14000 * i + 900 * group + j)
                    ops.append(dict(op="put", id=key, doc=state[key]))
            atomic(ops, branch)
        check_view(state, "--branch", branch)
        run("verify")

    check_view(base, "--snapshot", "base")
    preview = json.loads(run("merge", "worker", "--dry-run"))
    assert not preview["conflicts"]
    merged = json.loads(run("merge", "worker"))["changes"]
    assert merged == preview["changes"]
    combined = {k: views[b][k] for i, b in enumerate(branches) for k in keys[i::2] if k in views[b]}
    check_view(combined)
    before = json.loads(run("verify"))

    archive = root / "transfer"
    original = path
    run("dump", "--output", archive)
    path = root / "restored.bdb"
    run("load", archive)
    assert path.read_bytes() == original.read_bytes()
    target = root / "packed.bdb"
    run("compact", "--output", target)
    path = target
    check_view(combined)
    check_view(views["worker"], "--branch", "worker")
    check_view(base, "--snapshot", "base")
    after = json.loads(run("verify"))
    assert before["latest_rev"] == after["latest_rev"] == len(keys) + 2 * 8 * 879 + merged
    print(f"PASS indexed history, {merged} merged changes, {len(combined)} live keys, "
          f"{after['latest_rev']} revisions, {before['pages']} to {after['pages']} pages")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run Python with assertions enabled")
    with tempfile.TemporaryDirectory() as folder:
        exercise(Path(folder))
