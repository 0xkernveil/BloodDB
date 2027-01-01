"""Read and update the same Format 2 files with two real BloodDB CLI builds.

Run after make build, with --previous pointing at a trusted v0.7.0 through v0.9.0 build.
No network access or checkout changes. All databases are synthetic and local.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import random
import subprocess
import tempfile

from native import BIN, ROOT


def run(cli, path, command, *args, data=b""):
    proc = subprocess.run([cli, "--durability", "buffered", command, path, *args],
                          input=data, capture_output=True)
    if proc.returncode:
        raise AssertionError((cli.name, command, args, proc.stderr[:400]))
    return proc.stdout


def lines(rows):
    return b"\n".join(json.dumps(row, ensure_ascii=True).encode() for row in rows)


def mask(path):
    with path.open("rb") as stream:
        header = stream.read(64)
    assert int.from_bytes(header[8:10], "little") == 2
    return int.from_bytes(header[12:16], "little")


def retrieval(root, previous, current):
    path = root / "memory.bdb"
    digest, count = sha256(), 0
    rng = random.Random(801)
    words = ["ABC", "ABC_" + "x" * 130, "foo", "E", "abcd", "\u0451\u0416", "\u0401\u043b\u041a\u0430", "\u041f\u0415\u0427\u042c", "🚲",
             "😄\u041f\u0440\u0438\u0432\u0435\u0442", "CAFÉ", "ØVER", "X", "λ", "alpha", "ひ", "你好", "ß", "Z", "\u042f",
             "CODE_2", "e" * 65, "e" * 129, "UNDERSCORE_a"]
    options = words + ["x" * rng.randint(1, 240) for _ in range(50)] + ["!", ".", "\0", "\t", "\\", "\n", "//", "-", "%"]
    dimensions = (1, 4, 5, 129, 255, 256, 257, 768, 1025)

    def parity(*args, data=b""):
        nonlocal count
        a, b = [run(cli, path, *args, data=data) for cli in (previous, current)]
        assert a == b, (args, a[:300], b[:300])
        digest.update(a)
        count += 1

    def document(i):
        text = " ".join(rng.choices(options, k=rng.randint(0, 60)))
        if i % 3 == 0:
            return dict(op="put", id=f"d/{i}", text=text)
        value = {"a": [text, words[i % len(words)], 3, False, None], "t": {"escape": text}, "n": i}
        return dict(op="put", id=f"d/{i}", doc=value)

    def vector(size):
        return [rng.uniform(-1, 1) for _ in range(size)]

    run(previous, path, "init", "--memory")
    rows = [document(i) for i in range(600)]
    rows.extend(dict(op="vector", id=f"d/{i}", vector=vector(dimensions[i % len(dimensions)])) for i in range(640))
    rows.append({"op": "edge", "from": "d/0", "relation": "ref", "to": "d/1"})
    run(previous, path, "batch", "--atomic", data=lines(rows))
    run(previous, path, "snapshot", "create", "base")
    run(previous, path, "branch", "create", "old")
    run(previous, path, "batch", "--atomic", data=lines(document(i) for i in range(90)))
    run(previous, path, "batch", "--atomic", "--branch", "old", data=lines(document(i) for i in range(88, 98)))
    initial = path.read_bytes()
    assert mask(path) == 55
    parity("verify")
    selectors = (("--snapshot", "base"), ("--at", "531"), ("--branch", "old"))
    for i, word in enumerate(words):
        flags = selectors[i % 3]
        query = word + " " + rng.choice(words) + " " + rng.choice(words)
        parity("search", "--text", query, "--limit", "50", *flags)
        parity("search", "--text", query, "--limit", "50", "--vector", "[1,2,3,4]", *flags)
    for i in range(len(dimensions)):
        parity("vector", "search", "--id", f"d/{i}", "--limit", "61")
    suite = []
    for i in range(42):
        query = dict(id=str(i), text=" ".join(rng.choices(words, k=rng.randrange(1, 22))),
                     k=rng.randint(1, 70), relevant=[f"d/{i}", f"d/{i+1}"])
        if i % 3:
            query["vector"] = vector(dimensions[i % 4])
        suite.append(query)
    for left, right in [("snapshot:base", "branch:main"), ("branch:main", "branch:old"),
                        ("rev:723", "rev:889"), ("rev:29", "rev:29"), ("snapshot:base", "rev:73")]:
        parity("eval", "--compare", left, right, "--suite-stdin", data=lines(suite))
        parity("search-diff", "--text", "\u0451\u0436 abc", "--from", left, "--to", right, "--vector", "[1,0,2,3]")
    parity("bisect", "--text", "\u0451\u0436 abc", "--expect", "d/0", "--top", "5")
    parity("diff", "main", "old")
    parity("review", "old")
    parity("get-many", "--branches", "main,old", "--keys", "d/0,d/10,d/99")
    parity("scan", "--prefix", "d/1")
    # New commands must work on a pre-existing, untouched memory file.
    result = json.loads(run(current, path, "context", "--id", "d/0", "--limit", "1",
                            "--snapshot", "base", "--relation", "ref", "--explain"))
    assert [node["id"] for node in result["nodes"]] == ["d/0", "d/1"]
    assert result["seeds"][0]["explain"]["cosine"] == 1
    result = json.loads(run(current, path, "search", "--text", "foo", "--where", "n=2", "--snapshot", "base"))
    assert [hit["id"] for hit in result["hits"]] == ["d/2"]
    assert json.loads(run(current, path, "blame", "d/1", "--snapshot", "base"))["rev"] == 2
    assert path.read_bytes() == initial

    run(current, path, "put", "new", '{"v":"retained"}')
    run(current, path, "vector", "put", "new", "[1,2,0,0]")
    run(current, path, "edge", "add", "new", "ref", "d/1")
    parity("get", "new")
    parity("vector", "get", "new")
    parity("edge", "list", "new")
    parity("verify")
    assert path.read_bytes()[:64] == initial[:64]
    print(f"PASS {count} byte-identical replies, SHA-256 {digest.hexdigest()}")


def layouts(root, previous, current):
    for creator, peer, label in ((previous, current, "previous"), (current, previous, "current")):
        for extra, flags in (((), 39), (("--memory",), 55)):
            original = root / f"{label}-{flags}.bdb"
            retained = original.with_suffix(".retained.bdb")
            run(creator, original, "init", *extra)
            run(creator, original, "batch", "--atomic", data=lines(
                dict(op="put", id="k", doc={"n": i}) for i in range(10)))
            run(creator, original, "compact", "--output", retained, "--keep-last", "3")
            for path, required in ((original, flags), (retained, flags | 8)):
                assert mask(path) == required
                header = path.read_bytes()[:64]
                assert json.loads(run(peer, path, "get", "k"))["doc"] == {"n": 9}
                run(peer, path, "put", "k", '{"n":10}')
                assert json.loads(run(creator, path, "get", "k"))["doc"] == {"n": 10}
                assert run(creator, path, "verify") == run(peer, path, "verify")
                assert path.read_bytes()[:64] == header
    print("PASS both reader/writer directions on packed masks 39, 47, 55, 63")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--current", type=Path, default=BIN)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Use normal Python with assertions")
    previous, current = args.previous.resolve(), args.current.resolve()
    if subprocess.check_output([previous, "--version"]).strip() not in (b"blooddb 0.7.0", b"blooddb 0.8.0", b"blooddb 0.9.0"):
        parser.error("--previous must be a v0.7.0 through v0.9.0 CLI")
    if previous.samefile(current):
        parser.error("Supply two different binaries")
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
        retrieval(Path(tmp), previous, current)
        layouts(Path(tmp), previous, current)


if __name__ == "__main__":
    main()
