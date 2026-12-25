"""Multi-branch point reads through the native command dispatcher."""
import fcntl
import json
import subprocess

from native import BIN, StoreCase, records
from test_layout import original_header


class GetMany(StoreCase):
    def test_exact_values_and_order_at_1_10_100_heads(self):
        self.raw("put", "note", "--type", "text", "--stdin", data='a"\\\n\0雪'.encode())
        self.raw("put", "blob", "--type", "bytes", "--stdin", data=bytes(range(256)))
        names = []
        keys = ["note", "meta", "blob"]
        for n in (1, 10, 100):
            for i in range(len(names), n):
                name = f"run-{i:03}"
                self.raw("branch", "create", name)
                doc = '{"index":%d, "n":[9223372036854775807,-0,1.2300,3.00E-02]}' % i
                self.raw("put", "meta", doc, "--branch", name)
                names.append(name)
            heads = {b["name"]: b["commit"] for b in self.result("branch", "list")["branches"]}
            before = self.db.read_bytes()
            by_prefix = self.raw("get-many", "--branches-prefix", "run-", "--keys", ",".join(keys))
            explicit = self.raw("get-many", "--keys", ",".join(keys), "--branches", ",".join(reversed(names)))
            rows = by_prefix.splitlines(keepends=True)
            self.assertEqual(len(rows), n * len(keys))
            groups = [rows[j:j + len(keys)] for j in range(0, len(rows), len(keys))]
            self.assertEqual(explicit, b"".join(row for group in reversed(groups) for row in group))
            for name, group in zip(names, groups):
                for key, raw in zip(keys, group):
                    single = self.raw("get", key, "--branch", name)
                    value = json.loads(single)
                    kind = value.get("type", "json")
                    field = {"json": "doc", "text": "text", "bytes": "base64"}[kind]
                    expected = dict(branch=name, commit=heads[name], key=key, found=True,
                                    rev=value["rev"], kind=kind, **{field: value[field]})
                    self.assertEqual(json.loads(raw), expected)
                    # Compare the field and value bytes before any numeric conversion.
                    marker = f',"{field}":'.encode()
                    self.assertEqual(raw[raw.index(marker):], single[single.index(marker):])
            self.assertEqual(self.db.read_bytes(), before)

    def test_empty_heads_tombstones_and_branch_isolation(self):
        self.raw("branch", "create", "empty")
        self.raw("put", "item/alpha", '{"n":1}')
        self.raw("branch", "create", "release-a")
        self.raw("branch", "create", "release-b")
        self.raw("put", "item/alpha", "--type", "text", "new", "--branch", "release-b")
        args = ("get-many", "--branches", "release-b,release-a,empty", "--keys", "item/alpha,absent")
        rows = records(self.raw(*args))
        self.assertEqual(rows[0], dict(branch="release-b", commit=5, key="item/alpha",
                                       found=True, rev=2, kind="text", text="new"))
        self.assertEqual(rows[2], dict(branch="release-a", commit=2, key="item/alpha",
                                       found=True, rev=1, kind="json", doc={"n": 1}))
        self.assertEqual(rows[4], dict(branch="empty", commit=0, key="item/alpha", found=False))
        self.assertEqual(rows[1::2], [dict(branch=r["branch"], commit=r["commit"], key="absent",
                                             found=False) for r in rows[::2]])
        self.raw("delete", "item/alpha", "--branch", "release-b")
        deleted = records(self.raw(*args))
        self.assertEqual(deleted[0], dict(branch="release-b", commit=6, key="item/alpha", found=False))
        self.assertEqual(deleted[2:], rows[2:])
        self.assertEqual(records(self.raw(*args, "--limit", "3")), deleted[:3])
        self.assertEqual(self.result("get", "item/alpha")["doc"], {"n": 1})

    def test_prefix_live_names_and_implicit_heads(self):
        self.raw("snapshot", "create", "run-snapshot")
        names = ["run-λ", "run-z", "run-0", "run-A", 'run-"', "run-,", "run-é", "run-e\u0301"]
        for name in names + ["run-dropped", "other"]:
            self.raw("branch", "create", name)
        self.raw("branch", "drop", "run-dropped")
        self.raw("use", "run-λ")
        self.raw("put", 'doc/"', "--type", "text", "active")
        self.raw("put", 'doc/"', "--type", "text", "scoped", "--branch", "run-z")
        args = ("get-many", "--keys", 'doc/"', "--branches-prefix")
        rows = records(self.raw(*args, "run-"))
        self.assertEqual([r["branch"] for r in rows], sorted(names, key=str.encode))
        self.assertEqual({r["branch"]: r["text"] for r in rows if r["found"]},
                         {"run-λ": "active", "run-z": "scoped"})
        self.assertEqual([r["branch"] for r in records(self.raw(*args, ""))],
                         sorted(names + ["main", "other"]))
        self.assertEqual(self.raw(*args, "run-dropped"), b"")
        self.assertEqual(self.raw(*args, "run-snapshot"), b"")
        self.assertEqual(self.raw(*args, "unknown"), b"")
        self.assertEqual(records(self.raw(*args, "run-,"))[0]["branch"], "run-,")
        self.assertEqual(self.result("status")["branch"], "run-λ")

    def test_one_physical_line_for_multiline_json(self):
        doc = b'{\r\n "n": 1.2300,\n "s": "\\r\\n" \r}'
        self.raw("put", "doc/1", "--stdin", data=doc)
        data = self.raw("get-many", "--branches", "main", "--keys", "doc/1")
        self.assertEqual(data.count(b"\n"), 1)
        self.assertTrue(data.endswith(b',"doc":' + doc.replace(b"\r", b" ").replace(b"\n", b" ") + b"}\n"))
        self.assertEqual(self.raw("get", "doc/1", "--raw"), doc)

    def test_invalid_options_and_unknown_branches(self):
        branches, keys = ["--branches", "main"], ["--keys", "meta"]
        args = branches + keys
        bad = [[], branches, keys, args + ["--keys", "other"], args + branches,
               args + ["--branches-prefix", "m"], ["--branches-prefix", "m"] + args,
               ["--branches-prefix", "", "--branches-prefix", "m"] + keys,
               args + ["--limit", "1", "--limit", "2"], args + ["--limit"],
               args + ["--snapshot", "base"], args + ["--raw"], args + ["--branch", "main"]]
        bad += [args + ["--limit", s] for s in ["", "-1", "0", "+1", "1.5", "18446744073709551616"]]
        bad += [["--branches", s] + keys for s in
                ["", ",main", "main,", "main,,x", "main,main", "a:b", "a\nb", "é" * 49]]
        bad += [["--branches-prefix", s] + keys for s in ["a:b", "\r", "\n", "é" * 49]]
        bad += [branches + ["--keys", s] for s in ["", "a,", ",a", "a,,b", "a,a"]]
        for options in bad:
            with self.subTest(options=options):
                self.fail_with("ERR_INVALID_ARG", "get-many", *options)
        self.fail_with("ERR_INVALID_ID", "get-many", *branches, "--keys", "a,b\nc")
        self.fail_with("ERR_LIMIT_EXCEEDED", "get-many", *branches, "--keys", "é" * 129)
        self.fail_with("ERR_LIMIT_EXCEEDED", "get-many", *args, "--limit", "65537")
        self.fail_with("ERR_NOT_FOUND", "get-many", "--branches", "main,unknown", *keys, "--limit", "1", rc=3)

    def test_bounded_prefix_scan_and_maximum_product(self):
        names = [f"run-{i:03}" for i in range(256)]
        for name in reversed(names):
            self.call("--durability", "buffered", "branch", self.db, "create", name)
        keys = ",".join(f"doc/{i}" for i in range(256))
        args = ("get-many", "--branches-prefix", "run-", "--keys", keys)
        data = self.raw(*args, "--limit", "65536")
        self.assertEqual(data.count(b"\n"), 65536)
        self.assertEqual(self.raw("get-many", "--branches", ",".join(names), "--keys", keys), data)
        self.assertEqual(self.raw(*args, "--limit", "257"), b"".join(data.splitlines(keepends=True)[:257]))
        self.fail_with("ERR_LIMIT_EXCEEDED", "get-many", "--branches-prefix", "", "--keys", "x")
        self.fail_with("ERR_LIMIT_EXCEEDED", "get-many", "--branches", ",".join(names + ["main"]), "--keys", "x")
        self.fail_with("ERR_LIMIT_EXCEEDED", "get-many", "--branches", "main", "--keys", keys + ",extra")
        self.raw("branch", "create", "run-extra")
        self.fail_with("ERR_LIMIT_EXCEEDED", *args, "--limit", "1")
        self.assertEqual(len(self.result("branch", "list")["branches"]), 258)

    def test_shared_nonblocking_lock_and_legacy_rejection(self):
        args = ("--branches", "main", "--keys", "meta")
        with self.db.open("rb") as f:
            fcntl.flock(f, fcntl.LOCK_SH)
            self.assertFalse(self.result("get-many", *args)["found"])
            fcntl.flock(f, fcntl.LOCK_EX)
            self.fail_with("ERR_IO", "get-many", *args, rc=1)
        self.db = self.dir / "legacy.bdb"
        self.raw("init", "--format", "v0")
        self.fail_with("ERR_INVALID_ARG", "get-many", *args)
        self.db.write_bytes(original_header())
        self.raw("put", "meta", "{}")
        self.assertEqual(self.result("get-many", *args)["doc"], {})
        good = self.db.read_bytes()
        bad_ver = bytearray(good)
        bad_ver[8] = 3
        self.db.write_bytes(bad_ver)
        self.fail_with("ERR_CORRUPT", "get-many", *args, rc=4)
        from tests.wire import crc32c
        v3 = bytearray(bad_ver)
        v3[60:64] = crc32c(bytes(v3[:60])).to_bytes(4, "little")
        self.db.write_bytes(v3)
        self.fail_with("ERR_UNSUPPORTED_VERSION", "get-many", *args, rc=4)

    def test_truncation_torn_tail_and_damaged_scoped_payload(self):
        self.raw("branch", "create", "run-001")
        self.raw("put", "meta", '{"key":"payload"}', "--branch", "run-001")
        self.raw("index", "create", "--field", "key")
        good = self.db.read_bytes()
        args = ("get-many", "--branches", "run-001", "--keys", "meta")
        damaged = bytearray(good)
        damaged[good.index(b"payload")] ^= 1
        for data in (good[:32], good[:1024], good[:-1], damaged):
            self.db.write_bytes(data)
            self.fail_with("ERR_CORRUPT", *args, rc=4)
        self.db.write_bytes(good + b"TXN")
        self.fail_with("ERR_TORN_TAIL", *args, rc=4)

    def test_output_budget_counts_flushed_rows(self):
        self.raw("put", "blob", "--type", "bytes", "--stdin", data=bytes(1024**2))
        for i in range(48):
            self.call("--durability", "buffered", "branch", self.db, "create", f"run-{i}")
        args = [BIN, "get-many", self.db, "--branches-prefix", "run-", "--keys", "blob"]
        with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            self.assertEqual(sum(1 for _ in proc.stdout), 47)
            self.assertEqual(proc.wait(timeout=60), 2)
            self.assertEqual(json.load(proc.stderr)["error"]["code"], "ERR_LIMIT_EXCEEDED")
