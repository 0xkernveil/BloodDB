"""Independent wire checks, old-format migration, fault windows and typed I/O."""
import base64
import json
import os
import signal
import struct
import subprocess
import time

import test_cli
from native import BIN, StoreCase, lines, records
from wire import crc32c, fixtures, frame, header, sealed

PAGE = 4096
START = PAGE * 3
FOOT = 384


class Compatibility(StoreCase):
    # Reuse the same black-box edge cases on the new default format.
    test_limits = test_cli.NativeTests.test_limits_and_malformed_input
    test_multiline = test_cli.NativeTests.test_multiline_payload_byte_preservation_and_jsonl
    test_import = test_cli.NativeTests.test_stream_boundaries_and_first_failure
    test_large = test_cli.NativeTests.test_max_doc_and_cross_window
    test_lock = test_cli.NativeTests.test_locking_and_live_batch
    test_aliases = test_cli.NativeTests.test_database_symlinks_and_output_aliases
    test_parser = test_cli.NativeTests.test_batch_differential_json_acceptance


class FormatTests(StoreCase):
    def test_wire_and_derived_headers(self):
        original = self.db.read_bytes()
        self.assertEqual(len(original), START)
        self.assertEqual(original[:64], header(original[17:33], version=2, features=39))
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        for pos in (PAGE, PAGE * 2):
            self.assertEqual(original[pos:pos + 64], sealed(original[pos:pos + 60]))
        self.raw("put", "k", "--type", "text", "")
        self.raw("put", "k", "--type", "bytes", "--stdin", data=b"\0\xff")
        data = self.db.read_bytes()
        first = frame(1, 0, b"k", b"", 3, 1)
        second = frame(2, START + 64, b"k", b"\0\xff", 4, 1)
        self.assertEqual(data[START + 64:START + 64 + len(first)], first)
        self.assertEqual(data[-FOOT - len(second):-FOOT], second)
        self.assertEqual(data[-FOOT:], sealed(data[-FOOT:-4]))
        for side, gen in [(1, 1), (0, 2)]:
            pos = (1 + side) * PAGE
            magic, file_tag, seq, end, tag = struct.unpack_from("<4sIQQI", data, pos)
            self.assertEqual((magic, file_tag, seq), (b"SUP2", crc32c(data[:60]), gen))
            self.assertEqual(tag, crc32c(data[end - FOOT:end - 4]))
        for feature in (0, 3, 15, 0xffffffff):
            self.db.write_bytes(header(original[17:33], 2, feature) + data[64:])
            self.fail_with("ERR_UNSUPPORTED_VERSION", "get", "k", rc=4)

    def test_typed_empty_utf8_and_binary_round_trip(self):
        for kind in ("bytes", "text"):
            self.raw("put", kind, "--stdin", "--type", kind)
            self.assertEqual(self.raw("get", kind, "--raw"), b"")
        raw = bytes(range(256)) + os.urandom(4103)
        file = self.dir / "input"
        file.write_bytes(raw)
        self.raw("put", "k", "--type", "bytes", "--file", file)
        self.assertEqual(self.raw("get", "k", "--raw"), raw)
        self.assertEqual(base64.b64decode(self.result("get", "k")["base64"]), raw)
        self.raw("snapshot", "create", "frozen")
        self.raw("put", "k", "--type", "text", "two\nlines 🌍")
        self.assertEqual(self.result("get", "k")["text"], "two\nlines 🌍")
        self.fail_with("ERR_INVALID_TEXT", "put", "k", "--type", "text", "--stdin", data=b"\xff")
        self.raw("delete", "k")
        self.raw("restore", "k", "--rev", "3")
        self.assertEqual(self.raw("get", "k", "--snapshot", "frozen", "--raw"), raw)
        self.assertEqual(self.raw("get", "k", "--raw"), raw)
        history = self.result("history", "k")["revisions"]
        self.assertEqual([x.get("type") for x in history], ["bytes", "text", None, "bytes"])
        self.assertEqual(self.result("verify")["latest_rev"], 6)

    def test_snapshots_and_restoration_in_both_formats(self):
        self.raw("snapshot", "create", "k")
        self.fail_with("ERR_ALREADY_EXISTS", "snapshot", "create", "k")
        self.raw("put", "k", '{"n":1.2300, "q":-0}')
        self.raw("snapshot", "create", "saved")
        self.raw("delete", "k")
        self.fail_with("ERR_NOT_FOUND", "get", "k", "--snapshot", "k", rc=3)
        self.assertEqual([x["rev"] for x in self.result("snapshot", "list")["snapshots"]], [0, 1])
        self.assertEqual(self.raw("get", "k", "--snapshot", "saved", "--raw"), b'{"n":1.2300, "q":-0}')
        self.fail_with("ERR_INVALID_ARG", "put", "k", "{}", "--snapshot", "saved")
        self.raw("snapshot", "drop", "saved")
        self.fail_with("ERR_NOT_FOUND", "get", "k", "--snapshot", "saved", rc=3)
        self.assertEqual(self.result("verify")["latest_rev"], 2)

    def test_atomic_duplicate_keys_and_invalid_final_row(self):
        before = self.db.read_bytes()
        items = [dict(op="put", id="a", doc={"f": 10}), dict(op="put", id="a", text="🫚"),
                 dict(op="delete", id="a"), dict(op="put", id="a", base64="AAE=")]
        for invalid, code, rc in [
            (dict(op="delete", id="no"), "ERR_NOT_FOUND", 3),
            (dict(op="get", id="a"), "ERR_INVALID_ARG", 2),
            (dict(op="put", id="b", base64="!"), "ERR_INVALID_ARG", 2),
        ]:
            e = self.fail_with(code, "batch", "--atomic", rc=rc, data=lines(items + [invalid]))
            self.assertEqual(e["line"], 5)
            self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual([x["rev"] for x in self.atomic(*items)], [1, 2, 3, 4])
        self.assertEqual(self.raw("get", "a", "--raw"), b"\0\1")
        self.assertEqual(self.result("get", "a", "--rev", "2")["text"], "🫚")
        self.assertEqual(self.result("verify")["transactions"], 1)

    def test_prefix_scalar_collisions_and_shadowing(self):
        values = [None, "hello", True, 1, "1", 1.0, False, [], {"x": 1}]
        self.atomic(*(dict(op="put", id=f"é/{i}", doc={"field": x}) for i, x in enumerate(values)))
        self.raw("index", "create", "--field", "field")
        self.fail_with("ERR_ALREADY_EXISTS", "index", "create", "--field", "other")
        self.fail_with("ERR_NO_INDEX", "find", "--field", "other", "--eq", "null", rc=3)
        for i, x in enumerate(values[:7]):
            rows = records(self.raw("find", "--field", "field", "--eq", json.dumps(x)))
            self.assertEqual([r["id"] for r in rows], [f"é/{i}"])
        self.raw("put", "é/1", r'{"field": "\u0031"}')
        self.raw("delete", "é/4")
        self.assertEqual(self.raw("find", "--field", "field", "--eq", '"hello"'), b"")
        self.assertEqual(records(self.raw("find", "--field", "field", "--eq", '"1"'))[0]["id"], "é/1")
        self.assertEqual(len(records(self.raw("scan", "--prefix", "é/"))), 8)
        self.assertEqual(self.raw("scan", "--prefix", "e\u0301/"), b"")
        self.raw("verify")

    def test_legacy_dump_and_rebuild(self):
        old = fixtures()["history.bin"]
        self.db.write_bytes(old)
        archive = self.dir / "archive"
        target = self.dir / "new"
        self.raw("dump", "--output", archive)
        self.call("load", target, archive)
        self.assertEqual(self.db.read_bytes(), old)
        self.assertEqual(self.raw("history", "k"), self.call("history", target, "k"))
        self.assertEqual(self.call("get", target, "k", "--raw"), b'{"n":1.2300}')
        self.call("load", target, archive, rc=2, error="ERR_ALREADY_EXISTS")
        self.db.write_bytes(old + b"REC")
        self.raw("repair")
        self.assertEqual(self.db.read_bytes(), old)
        self.assertEqual(self.db.with_suffix(".bdb.bak").read_bytes(), old + b"REC")

    def test_archive_rejects_truncation_bitrot_and_trailing_data(self):
        self.atomic(*(dict(op="put", id=str(i), doc={"x": i}) for i in range(600)))
        archive = self.dir / "archive"
        dst = self.dir / "out"
        self.raw("dump", "--output", archive)
        raw = archive.read_bytes()
        self.assertLess(len(raw), self.db.stat().st_size)
        self.call("load", dst, archive)
        self.assertEqual(dst.read_bytes(), self.db.read_bytes())
        dst.unlink()
        for bad in (raw[:30], raw[:-1], raw + b"!", raw[:90] + b"\x7f" + raw[91:]):
            archive.write_bytes(bad)
            self.call("load", dst, archive, rc=4, error="ERR_CORRUPT")
            self.assertFalse(dst.exists())
        self.assertFalse(list(self.dir.glob("*.tmp")))

    def test_fast_open_and_full_verification_are_different(self):
        self.raw("put", "a", "--type", "text", "old")
        self.atomic(*(dict(op="put", id=str(i), doc={}) for i in range(600)))
        self.raw("put", "a", "--type", "text", "new")
        valid = self.db.read_bytes()
        bad = valid.replace(b"old", b"bad", 1)
        self.db.write_bytes(bad)
        self.assertEqual(self.result("get", "a")["text"], "new")
        for op in ("verify", "repair"):
            self.fail_with("ERR_CORRUPT", op, rc=4)
        self.assertEqual(self.db.read_bytes(), bad)
        self.assertFalse(self.db.with_suffix(".bdb.bak").exists())

    def test_divergent_files_reject_stale_slots_and_cross_file_pages(self):
        origin = self.db.read_bytes()
        copies = []
        for x in (0, 1):
            self.db.write_bytes(origin)
            self.atomic(*(dict(op="put", id=f"k{i:05}", doc={"x": x}) for i in range(600)))
            copies.append(self.db.read_bytes())
        a, b = copies
        self.assertEqual(len(a), len(b))
        self.db.write_bytes(a[:START] + b[START:])
        self.fail_with("ERR_CORRUPT", "get", "k00001", rc=4)
        pa, pb = a.index(b"PAG2"), b.index(b"PAG2")
        self.assertEqual(pa, pb)
        broken = a[:pa] + b[pb:pb + PAGE] + a[pa + PAGE:]
        self.db.write_bytes(broken)
        self.fail_with("ERR_CORRUPT", "get", "k00001", rc=4)
        self.fail_with("ERR_CORRUPT", "verify", rc=4)
        backup = self.dir / "backup"
        backup.write_bytes(b"existing")
        self.fail_with("ERR_ALREADY_EXISTS", "repair", "--backup", backup)
        self.assertEqual(backup.read_bytes(), b"existing")
        self.assertEqual(self.db.read_bytes(), broken)
        self.raw("repair")
        self.assertEqual(self.db.read_bytes(), a)
        self.assertEqual(self.db.with_suffix(".bdb.bak").read_bytes(), broken)
        self.assertEqual(self.result("repair"), {"changed": False, "latest_rev": 600})

    def test_atomic_publication_cuts_and_previously_acknowledged_eof(self):
        self.raw("put", "base", "{}")
        before = self.db.read_bytes()
        self.atomic(dict(op="put", id="a", text="value"), dict(op="delete", id="base"))
        after = self.db.read_bytes()
        tail = after[len(before):]
        for cut in (1, 4, 12, 63, 64, 71, 100, len(tail) - FOOT, len(tail) - 1, len(tail)):
            captured = before + tail[:cut]
            self.db.write_bytes(captured)
            self.fail_with("ERR_TORN_TAIL", "put", "k", "{}", rc=4)
            dest = self.dir / f"out{cut}"
            self.raw("recover", "--output", dest)
            self.assertEqual(dest.read_bytes(), before if cut < len(tail) else after)
            self.assertEqual(self.db.read_bytes(), captured)
        self.db.write_bytes(after[:-1])
        self.fail_with("ERR_CORRUPT", "repair", rc=4)
        self.assertEqual(self.db.read_bytes(), after[:-1])
        for pos in (PAGE, 2 * PAGE):
            broken = after[:pos] + b"x" + after[pos+1:]
            self.db.write_bytes(broken)
            self.fail_with("ERR_CORRUPT", "verify", rc=4)
            dest = self.dir / f"slot{pos}"
            self.raw("recover", "--output", dest)
            self.assertEqual(dest.read_bytes(), after)

    def assert_rebuilds(self, damaged, expected):
        self.db.write_bytes(damaged)
        dst = self.dir / "recovered"
        self.raw("recover", "--output", dst)
        self.assertEqual(self.db.read_bytes(), damaged)
        self.assertEqual(dst.read_bytes(), expected)
        self.call("verify", dst)
        dst.unlink()
        self.assertTrue(self.result("repair")["changed"])
        self.assertEqual(self.db.read_bytes(), expected)
        self.raw("verify")
        backup = self.db.with_suffix(".bdb.bak")
        self.assertEqual(backup.read_bytes(), damaged)
        backup.unlink()

    def assert_closed(self, damaged):
        self.db.write_bytes(damaged)
        dst = self.dir / "rejected"
        self.fail_with("ERR_CORRUPT", "recover", "--output", dst, rc=4)
        self.fail_with("ERR_CORRUPT", "repair", rc=4)
        self.assertEqual(self.db.read_bytes(), damaged)
        self.assertFalse(dst.exists())
        self.assertFalse(self.db.with_suffix(".bdb.bak").exists())
        self.assertFalse(list(self.dir.glob("*.tmp")))

    def test_unpublished_corruption_stops_at_last_seal(self):
        self.raw("put", "one", "{}")
        old = self.db.read_bytes()
        for n in (63, 64, 129):
            for fill in (b"\0", b"X"):
                with self.subTest(n=n, fill=fill):
                    damaged = old + fill * n
                    self.db.write_bytes(damaged)
                    self.fail_with("ERR_TORN_TAIL", "get", "one", rc=4)
                    self.assert_rebuilds(damaged, old)
        self.raw("put", "two", "{}")
        new = self.db.read_bytes()
        tail = new[len(old):]
        for pos in (0, 64, len(tail) - 1):
            broken = tail[:pos] + bytes([tail[pos] ^ 1]) + tail[pos + 1:]
            self.assert_rebuilds(old + broken, old)
            self.assert_closed(new[:len(old)] + broken + bytes(64))
        self.assert_rebuilds(old + tail + bytes(64), new)

    def test_dropped_second_sync_slot_after_retry(self):
        for key in ("one", "two"):
            self.raw("put", key, "{}")
        old = self.db.read_bytes()
        for key in ("three", "four"):
            self.raw("put", key, "{}")
        new = self.db.read_bytes()
        # Generation 3 was visible to the retry but lost on power failure.
        cut = new[:2 * PAGE] + old[2 * PAGE:START] + new[START:]
        self.db.write_bytes(cut)
        error = self.fail_with("ERR_CORRUPT", "get", "four", rc=4)
        self.assertIn("recover", error["hint"])
        self.fail_with("ERR_CORRUPT", "verify", rc=4)
        self.assert_rebuilds(cut, new)
        self.assertEqual(self.result("verify")["transactions"], 4)

    def test_buffered_root_before_data_requires_explicit_fallback(self):
        for key in ("one", "two"):
            self.raw("put", key, "{}")
        old = self.db.read_bytes()
        self.call("--durability", "buffered", "put", self.db, "three", "{}")
        new = self.db.read_bytes()
        dst = self.dir / "salvaged"
        ok = self.result("recover", "--output", dst, "--fallback-slot")
        self.assertFalse(ok.get("fallback_slot", False))
        self.assertEqual(dst.read_bytes(), new)
        dst.unlink()
        # A checksummed root with a wrong seal tag must not re-adopt the
        # otherwise intact third transaction when replaying the older root.
        pos = PAGE * 2
        slot = bytearray(new[pos:pos + 60])
        slot[24] ^= 1
        wrong_tag = new[:pos] + sealed(slot) + new[pos + 64:]
        for cut in (new[:12288] + old[12288:], wrong_tag, new[:-1] + bytes([new[-1] ^ 1])):
            self.assert_closed(cut)
            self.fail_with("ERR_INVALID_ARG", "repair", "--fallback-slot")
            report = self.result("recover", "--fallback-slot", "--output", dst)
            self.assertIs(report["fallback_slot"], True)
            self.assertEqual(report["dropped_gen"], 3)
            self.assertEqual(report["recovered_rev"], 2)
            self.assertEqual(self.db.read_bytes(), cut)
            self.assertEqual(dst.read_bytes(), old)
            self.assertEqual(json.loads(self.call("verify", dst))["transactions"], 2)
            for key in ("one", "two"):
                self.assertEqual(self.call("get", dst, key, "--raw"), b"{}")
            dst.unlink()
        # A corrupt common prefix or a missing older slot cannot be salvaged.
        for pos in (START, PAGE):
            self.db.write_bytes(cut[:pos] + b"!" + cut[pos + 1:])
            self.fail_with("ERR_CORRUPT", "recover", "--output", dst, "--fallback-slot", rc=4)
            self.assertFalse(dst.exists())

    def test_kill_between_import_groups(self):
        self.raw("put", "base", "{}")
        source = self.dir / "bulk"
        source.write_bytes(b'{"id":"a","n":1}\n' * 450000)
        with subprocess.Popen([BIN, "--durability", "buffered", "import", self.db, source,
                               "--id-field", "id"], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            deadline = time.monotonic() + 8
            while self.db.stat().st_size < 1100000 and time.monotonic() < deadline and p.poll() is None:
                time.sleep(0.0005)
            p.kill()
            p.communicate(timeout=10)
            self.assertEqual(p.returncode, -signal.SIGKILL)
        destination = self.dir / "recovered"
        r = self.result("recover", "--output", destination)
        self.assertGreater(r["recovered_rev"], 1)
        self.assertEqual((r["recovered_rev"] - 1) % 16384, 0)
        self.assertEqual(json.loads(self.call("verify", destination))["latest_rev"], r["recovered_rev"])
        self.assertEqual(self.call("get", destination, "base", "--raw"), b"{}")
