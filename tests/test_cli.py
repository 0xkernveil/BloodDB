"""End-to-end tests, using real child processes and an independent file encoder."""
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import struct
import subprocess as sp
import tempfile
import time
import unittest

from wire import GOLDEN, fixtures, frame, header, sealed

ROOT = Path(__file__).resolve().parents[1]
BIN = Path(os.environ.get("BLOODDB_BIN", ROOT / "build/blooddb")).resolve()
LIMIT = 16 * 1024**2


@unittest.skipUnless(BIN.is_file(), "build blooddb before running the native suite")
class NativeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.db = self.dir / "test.bdb"
        self.call("init", self.db, "--format", "v0")

    def call(self, *args, data=b"", error=None, rc=0):
        proc = sp.run([BIN, *args], input=data, capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, rc, (args[:2], proc.stderr[:300]))
        if error:
            self.assertFalse(proc.stdout)
            self.assertEqual(json.loads(proc.stderr)["error"]["code"], error)
            return json.loads(proc.stderr)["error"]
        self.assertEqual(proc.stderr, b"")
        return proc.stdout

    def test_fault_sweep_vector_matches_oracle(self):
        from reference.model import BloodDBOracle
        oracle = BloodDBOracle()
        oracle.put("k", '{"x":1.2300}')
        oracle.put("k", '{"x":2}')
        oracle.delete("k")
        oracle.restore("k", rev=1)
        expected = [header(bytes(16))]
        prev = 0
        for rev in range(1, 5):
            payload = b"" if rev == 3 else oracle.get_raw_payload("k", rev=rev)
            item = frame(rev, prev, b"k", payload)
            prev = sum(map(len, expected))
            expected.append(item)
        tests = (ROOT / "src/fault_tests.blood").read_text()
        golden = re.findall(r'golden.push_hex_decoded\("([0-9a-f]+)"\)', tests)
        self.assertEqual(list(map(bytes.fromhex, golden)), expected)

    def test_wire_identity_permissions_and_no_clobber(self):
        original = self.db.read_bytes()
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        self.assertEqual(header(original[17:33]), original)
        other = self.dir / "new"
        self.call("init", other)
        self.assertNotEqual(other.read_bytes()[17:33], original[17:33])
        self.call("init", self.db, rc=2, error="ERR_ALREADY_EXISTS")
        self.call("recover", self.db, "--output", other, rc=2, error="ERR_ALREADY_EXISTS")
        self.assertEqual(self.db.read_bytes(), original)
        value = b'{"n":1.2300}'
        self.call("put", self.db, "k", "--stdin", data=value)
        self.call("delete", self.db, "k")
        self.call("restore", self.db, "k", "--rev", "1")
        self.assertEqual(self.db.read_bytes(), original + fixtures()["history.bin"][64:])
        self.assertIn(value, self.call("get", self.db, "k"))
        for name, blob in fixtures().items():
            self.assertEqual((GOLDEN / name).read_bytes(), blob)

    def test_all_torn_cuts_recover_exact_verified_prefix(self):
        prefix = header() + frame(1, 0)
        final = frame(2, 64, value=b'{"n":2}')
        out = self.dir / "fixed"
        for cut in range(1, len(final)):
            blob = prefix + final[:cut]
            self.db.write_bytes(blob)
            self.call("put", self.db, "k", "{}", error="ERR_TORN_TAIL", rc=4)
            r = json.loads(self.call("recover", self.db, "--output", out))
            self.assertEqual((r["recovered_rev"], r["valid_bytes"], r["dropped_trailing_bytes"]),
                             (1, len(prefix), cut))
            self.assertEqual(out.read_bytes(), prefix)
            self.assertEqual(self.db.read_bytes(), blob)
            out.unlink()

    def test_integrity_including_valid_crc_invalid_semantics(self):
        h = header()
        first = frame(1, 0)
        deleted = frame(2, 64, value=b"")
        damaged = bytearray(first)
        damaged[40] ^= 1
        invalid = [
            b"", h[:63], b"X" + h[1:], h[:-1] + bytes([h[-1] ^ 1]),
            h + b"bad", h + frame(1, 0, key=b""), h + frame(1, 0, key=b"\xff"),
            h + frame(1, 0, key=b"\0"), h + frame(1, 0, key=b"a"*257),
            h + frame(1, 0, value=b"[]"), h + frame(1, 0, value=b'{"x":1,"x":1}'),
            h + frame(1, 0, value=b'{"x":1e400}'), h + frame(1, 0, kind=0),
            h + frame(1, 64), h + frame(1, 0, value=b""), h + frame(2, 0),
            h + first + frame(2, 0), h + first + frame(2, 64, key=b"z"),
            h + first + frame(3, 64), h + first + frame(2, len(h + first)),
            h + first + deleted + frame(3, len(h + first), value=b""),
            h + damaged + deleted, h + first + deleted + damaged,
            h + first + frame(2, 64, value=b"{}", kind=2),
            h + sealed(first[:28] + struct.pack("<II", 0xffffffff, 44)),
            h + sealed(first[:32] + struct.pack("<I", 46)),
        ]
        for data in invalid:
            self.db.write_bytes(data)
            dst = self.dir / "recover"
            self.call("recover", self.db, "--output", dst, error="ERR_CORRUPT", rc=4)
            self.assertEqual(self.db.read_bytes(), data)
            self.assertFalse(dst.exists())
        for data in [header(version=2), header(features=2), header(algo=3),
                     sealed(h[:59]+b"\1"), h+frame(1, 0, flags=1), h+frame(1, 0, kind=3)]:
            self.db.write_bytes(data)
            self.call("get", self.db, "k", error="ERR_UNSUPPORTED_VERSION", rc=4)

    def test_complete_frame_bit_rot(self):
        raw = fixtures()["history.bin"]
        for pos in range(len(raw)):
            self.db.write_bytes(raw[:pos] + bytes([raw[pos] ^ 1]) + raw[pos+1:])
            self.call("history", self.db, "k", error="ERR_CORRUPT", rc=4)

    def test_multiline_payload_byte_preservation_and_jsonl(self):
        raw = ' \t{\r\n "n":-0,\n "key":"a\\n\\t\u2028\u2029é", "v":1.2300  } \n'.encode()
        key = 'x"\\\t🚀'
        self.call("put", self.db, key, "--stdin", data=raw)
        self.call("put", self.db, key, "{}")
        self.call("restore", self.db, key, "--rev", "1")
        self.assertIn(raw, self.call("get", self.db, key))
        self.assertEqual(self.db.read_bytes().count(raw), 2)
        self.assertEqual(self.call("export", self.db, "--format", "jsonl").count(b"\n"), 1)
        batch = self.call("batch", self.db, data=b"".join(
            json.dumps(dict(op=op, id=key)).encode()+b"\n" for op in ["get", "history"]))
        self.assertEqual(batch.count(b"\n"), 2)
        self.assertEqual(json.loads(batch.split(b"\n")[0])["doc"], json.loads(raw))
        self.assertEqual(len(json.loads(batch.split(b"\n")[1])["revisions"]), 3)

    def test_stream_boundaries_and_first_failure(self):
        line = b' {"id":"aaaa","key":"' + b"x"*67000 + b'"} \t'
        second = '{"id":"b","s":"\u2028\u2029"}'.encode()
        inp = self.dir / "data"
        inp.write_bytes(b" \t\r\n" + line + b"\r\n" + second + b'\n\n{"id":"c","a":1,"\\u0061":2}\n{"id":"bad"}')
        result = self.call("import", self.db, inp, "--id-field", "id", rc=2, error="ERR_DUPLICATE_KEY")
        self.assertEqual((result["line"], result["imported"]), (5, 2))
        self.assertIn(line, self.call("get", self.db, "aaaa"))
        self.assertIn(second, self.call("get", self.db, "b"))
        self.call("get", self.db, "bad", rc=3, error="ERR_NOT_FOUND")
        inp.write_bytes(b'{"id":"final"}')
        self.assertEqual(json.loads(self.call("import", self.db, inp, "--id-field", "id"))["latest_rev"], 3)
        self.call("import", self.db, self.db, "--id-field", "id", rc=2, error="ERR_INVALID_ARG")

    def test_limits_and_malformed_input(self):
        old = self.db.read_bytes()
        for bad in [b"[]", b'{"x":"\xff"}', br'{"x":"\ud800"}', br'{"\udc00":1}',
                    b'{"x":1e-400}', b'{"x":1e400}', b'{"x":9223372036854775808}', b"{}null", b"\0"]:
            self.call("put", self.db, "k", "--stdin", data=bad, error="ERR_INVALID_JSON", rc=2)
        for large in [b'{"n":'+b'9'*5000+b'}', b'{"a":'+b'['*20000+b']'*20000+b'}']:
            self.call("put", self.db, "x", "--stdin", data=large, error="ERR_LIMIT_EXCEEDED", rc=2)
        for key in ["", "a\nb", "\r"]:
            self.call("put", self.db, key, "{}", error="ERR_INVALID_ID", rc=2)
        for rev in ["-1", "3.14", "+1", "0", "18446744073709551616", ""]:
            self.call("get", self.db, "x", "--rev", rev, error="ERR_INVALID_ARG", rc=2)
        self.call("put", self.db, "я"*129, "{}", error="ERR_LIMIT_EXCEEDED", rc=2)
        self.assertEqual(self.db.read_bytes(), old)
        self.call("put", self.db, "я"*128, "{}")
        self.call("get", self.db, "я"*128, "--rev", "18446744073709551615", error="ERR_REV_OUT_OF_RANGE", rc=3)

    def test_max_doc_and_cross_window(self):
        payload = b'{"a":"' + b"a"*(LIMIT-8) + b'"}'
        path = self.dir / "input"
        path.write_bytes(payload)
        self.call("put", self.db, "first", "{}")
        self.call("put", self.db, "big", "--file", path)
        self.call("put", self.db, "final", "{}")
        self.assertIn(payload, self.call("get", self.db, "big"))
        self.call("put", self.db, "over", "--stdin", data=payload+b" ", rc=2, error="ERR_LIMIT_EXCEEDED")
        self.assertEqual(json.loads(self.call("get", self.db, "final"))["rev"], 3)

    def test_locking_and_live_batch(self):
        with self.db.open("rb") as f:
            fcntl.flock(f, fcntl.LOCK_SH)
            self.call("put", self.db, "x", "{}", rc=1, error="ERR_IO")
            self.call("get", self.db, "x", rc=3, error="ERR_NOT_FOUND")
        with sp.Popen([BIN, "batch", self.db], stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE) as p:
            p.stdin.write(b'{"op":"put","id":"x","doc":{"n":1.2300}}\n')
            p.stdin.flush()
            import select
            self.assertTrue(select.select([p.stdout], [], [], 5)[0])
            self.assertEqual(json.loads(p.stdout.readline())["rev"], 1)
            self.call("get", self.db, "x", rc=1, error="ERR_IO")
            self.call("delete", self.db, "x", rc=1, error="ERR_IO")
            data, err = p.communicate(b'{}x\n{"op":"delete","id":"no"}\n{"op":"get","id":"x"}', timeout=5)
            self.assertEqual((p.returncode, err), (0, b""))
            self.assertEqual([json.loads(s)["error"]["code"] for s in data.splitlines()[:2]],
                             ["ERR_INVALID_JSON", "ERR_NOT_FOUND"])
            self.assertIn(b"1.2300", data)
        self.call("delete", self.db, "x")

    def test_utf8_identity_order_and_local_paths(self):
        # The filesystem may normalize filenames. IDs inside the log are byte-exact.
        directory = self.dir / "тест с пробелом"
        directory.mkdir()
        db = directory / "журнал.bdb"
        self.call("init", db)
        keys = ["я", "é", "e\u0301", "a", " A ", "🚀", "ё", "Z", "таб\t"]
        ops = [dict(op="put", id=k, doc={"ключ": k}) for k in keys]
        ops.append(dict(op="delete", id="a"))
        stream = "".join(json.dumps(x, ensure_ascii=False)+"\n" for x in ops).encode()
        out = self.call("--durability", "buffered", "batch", db, data=stream)
        self.assertEqual([json.loads(r)["rev"] for r in out.splitlines()], list(range(1, len(ops)+1)))
        live = list(map(json.loads, self.call("export", db, "--format", "jsonl").splitlines()))
        expected = sorted((k for k in keys if k != "a"), key=lambda k: k.encode("utf-8"))
        self.assertEqual([r["id"] for r in live], expected)
        self.assertEqual([r["doc"]["ключ"] for r in live], expected)
        all_rows = self.call("export", db, "--format", "jsonl", "--all-revisions")
        self.assertEqual([json.loads(r)["id"] for r in all_rows.splitlines()], keys + ["a"])

    def test_database_symlinks_and_output_aliases(self):
        original = self.db.read_bytes()
        alias = self.dir / "alias"
        alias.symlink_to(self.db)
        self.call("get", alias, "k", error="ERR_IO", rc=1)
        self.call("put", alias, "k", "{}", error="ERR_IO", rc=1)
        hardlink = self.dir / "same-file"
        os.link(self.db, hardlink)
        self.call("import", self.db, hardlink, "--id-field", "id", error="ERR_INVALID_ARG", rc=2)
        for out in (alias, hardlink, self.db):
            self.call("recover", self.db, "--output", out, error="ERR_ALREADY_EXISTS", rc=2)
        self.assertTrue(alias.is_symlink())
        self.assertEqual(hardlink.read_bytes(), original)
        self.assertEqual(self.db.read_bytes(), original)

    def test_batch_depth_envelope_and_recovery(self):
        def envelope(raw, tail=b'"op":"put","id":"doc"'):
            return b'{"doc": \t' + raw + b'  , ' + tail + b'}\n'

        def nested(count):
            return b'{"a":' + b'['*count + b']'*count + b'}'

        valid = nested(63)
        payload = b'{"x" : -0, "n": 1.2300, "object":{"key":"\\"}"}}'
        data = (envelope(valid) + envelope(nested(64)) + envelope(nested(20000))
                + envelope(b'{"x":1,"\\u0078":2}') + envelope(b'{"a":"\xff"}')
                + envelope(b'{}', b'"id":"x","op":"put","rev":1')
                + envelope(b'{}', b'"id":"x","op":"put","doc":{}')
                + envelope(payload) + b'{"id":"doc","op":"get"}')
        lines = self.call("batch", self.db, data=data).splitlines()
        answers = list(map(json.loads, lines))
        self.assertEqual(len(answers), 9)
        self.assertEqual(answers[0]["rev"], 1)
        self.assertEqual([x["error"]["code"] for x in answers[1:-2]],
                         ["ERR_LIMIT_EXCEEDED", "ERR_LIMIT_EXCEEDED", "ERR_DUPLICATE_KEY",
                          "ERR_INVALID_JSON", "ERR_INVALID_ARG", "ERR_DUPLICATE_KEY"])
        self.assertEqual([x["rev"] for x in answers[-2:]], [2, 2])
        self.assertIn(payload, lines[-1])
        first = frame(1, 0, b"doc", valid)
        self.assertEqual(self.db.read_bytes()[64:], first + frame(2, 64, b"doc", payload))

    def test_batch_differential_json_acceptance(self):
        from reference.model import parse_and_validate_json_object, BloodDBError
        import random
        rng = random.Random(99)
        samples = []
        for _ in range(5000):
            digits = str(rng.randint(10, 10**18))
            literal = (rng.choice(["", "-"]) + digits[:1] + "." + digits[1:]
                       + rng.choice(["e", "E"]) + str(rng.randint(-350, 350)))
            samples.append(b'{"n":' + literal.encode("ascii") + b'}')
        alphabet = [x for x in range(256) if x not in {10, 13}]
        for doc in [b"{}", br'{"n":true, "z":[null, 1, 2, {"k":"\uD800\uDC00"}]}',
                    br'{"str":"\" quote \\\\ backslash"}']:
            for _ in range(1500):
                pos = rng.randrange(len(doc))
                samples.append(doc[:pos] + bytes([rng.choice(alphabet)]) + doc[pos+1:])
        requests = b"".join(b'{"op":"put","id":"x","doc":' + doc + b'}\n' for doc in samples)
        output = self.call("--durability", "buffered", "batch", self.db, data=requests)
        rev = 0
        for line, doc in zip(output.split(b"\n")[:-1], samples, strict=True):
            result = json.loads(line)
            try:
                parse_and_validate_json_object(doc)
            except BloodDBError:
                self.assertIn("error", result, doc)
            else:
                rev += 1
                self.assertEqual(result, dict(op="put", id="x", rev=rev), doc)
        self.assertGreater(rev, 0)
        self.assertEqual(json.loads(self.call("get", self.db, "x"))["rev"], rev)

    def test_reordered_unsynced_suffix_cannot_skip_a_gap(self):
        prefix = header() + frame(1, 0)
        second = frame(2, 64)
        third = frame(3, len(prefix))
        for suffix in [third + second, bytes(len(second)) + third, third,
                       second[:40] + bytes(len(second)-40) + third]:
            self.db.write_bytes(prefix + suffix)
            target = self.dir / "new"
            self.call("recover", self.db, "--output", target, rc=4, error="ERR_CORRUPT")
            self.assertFalse(target.exists())
            self.assertEqual(self.db.read_bytes(), prefix + suffix)

    def test_process_kill_mid_import(self):
        self.call("put", self.db, "base", '{"important":true}')
        original = self.db.read_bytes()
        line = b'{"id":"same","n":1}\n'
        src = self.dir / "many"
        src.write_bytes(line * 200000)
        with sp.Popen([BIN, "--durability", "buffered", "import", self.db, src, "--id-field", "id"],
                      stdout=sp.PIPE, stderr=sp.PIPE) as p:
            deadline = time.monotonic() + 5
            while self.db.stat().st_size < 4096 and time.monotonic() < deadline and p.poll() is None:
                time.sleep(0.0005)
            p.kill()
            p.communicate(timeout=5)
            self.assertEqual(p.returncode, -signal.SIGKILL)
        captured = self.db.read_bytes()
        self.assertTrue(captured.startswith(original))
        recovered = self.dir / "recovered"
        summary = json.loads(self.call("recover", self.db, "--output", recovered))
        n = summary["recovered_rev"] - 1
        self.assertTrue(0 < n < 200000)
        expected = bytearray(original)
        prev = 0
        for i in range(n):
            new = frame(i+2, prev, b"same", line[:-1])
            prev = len(expected)
            expected.extend(new)
        self.assertEqual(recovered.read_bytes(), expected)
        self.assertEqual(len(captured) - len(expected), summary["dropped_trailing_bytes"])
        self.assertEqual(self.db.read_bytes(), captured)
        self.assertTrue(json.loads(self.call("get", recovered, "base"))["doc"]["important"])
