"""Optional advisory-lock busy timeout for contended BloodDB processes."""
import fcntl
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BIN = Path(os.environ.get("BLOODDB_BIN", ROOT / "build/blooddb")).resolve()
LIB = ROOT / ("build/libblooddb.dylib" if sys.platform == "darwin" else "build/libblooddb.so")


@unittest.skipUnless(BIN.is_file(), "build blooddb before running the native suite")
class LockTimeoutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.db = self.dir / "test.bdb"
        self.call("init", self.db)

    def call(self, *args, data=b"", error=None, rc=0, timeout=30):
        proc = sp.run([BIN, *map(str, args)], input=data, capture_output=True, timeout=timeout)
        self.assertEqual(proc.returncode, rc, (args[:4], proc.stderr[:300], proc.stdout[:120]))
        if error:
            self.assertFalse(proc.stdout)
            self.assertEqual(json.loads(proc.stderr)["error"]["code"], error)
            return json.loads(proc.stderr)["error"]
        self.assertEqual(proc.stderr, b"")
        return proc.stdout

    def hold(self, exclusive=True):
        handle = self.db.open("rb")
        self.addCleanup(handle.close)
        fcntl.flock(handle, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        return handle

    def test_default_timeout_fails_fast_while_lock_is_held(self):
        self.hold()
        started = time.monotonic()
        self.call("put", self.db, "x", "{}", rc=1, error="ERR_IO")
        self.call("--lock-timeout-ms", "0", "put", self.db, "x", "{}", rc=1, error="ERR_IO")
        self.assertLess(time.monotonic() - started, 0.5)
        self.call("status", self.db, rc=1, error="ERR_IO")

    def test_positive_timeout_succeeds_after_holder_releases(self):
        holder = self.hold()
        proc = sp.Popen([BIN, "--lock-timeout-ms", "3000", "put", self.db, "waited", "{}"],
                        stdout=sp.PIPE, stderr=sp.PIPE)
        time.sleep(0.2)
        self.assertIsNone(proc.poll())
        fcntl.flock(holder, fcntl.LOCK_UN)
        holder.close()
        out, err = proc.communicate(timeout=5)
        self.assertEqual((proc.returncode, err), (0, b""), err)
        self.assertEqual(json.loads(out)["id"], "waited")
        self.assertEqual(json.loads(self.call("get", self.db, "waited"))["rev"], 1)

    def test_positive_timeout_expires_with_err_io(self):
        holder = self.hold()
        started = time.monotonic()
        self.call("--lock-timeout-ms", "250", "put", self.db, "x", "{}", rc=1, error="ERR_IO")
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 0.2)
        self.assertLess(elapsed, 2.0)
        fcntl.flock(holder, fcntl.LOCK_UN)
        holder.close()
        self.call("get", self.db, "x", rc=3, error="ERR_NOT_FOUND")

    def test_invalid_timeout_values_are_rejected(self):
        for value in ("-1", "60001", "abc", "1.5", "+10", "", "08ms",
                      "18446744073709551616", "999999999999999999999"):
            self.call("--lock-timeout-ms", value, "status", self.db, rc=2, error="ERR_INVALID_ARG")
        self.call("--lock-timeout-ms", "status", self.db, rc=2, error="ERR_INVALID_ARG")
        self.call("--lock-timeout-ms", "10", "--lock-timeout-ms", "10", "status", self.db,
                  rc=2, error="ERR_INVALID_ARG")
        self.call("--durability", "buffered", "--lock-timeout-ms", "0", "status", self.db)
        self.call("--lock-timeout-ms", "0", "--durability", "durable", "status", self.db)

    def test_non_contention_io_errors_are_not_retried(self):
        alias = self.dir / "alias.bdb"
        os.link(self.db, alias)
        started = time.monotonic()
        self.call("--lock-timeout-ms", "1000", "put", alias, "k", "{}", rc=1, error="ERR_IO")
        self.assertLess(time.monotonic() - started, 0.5)
        denied = self.dir / "denied.bdb"
        denied.write_bytes(self.db.read_bytes())
        denied.chmod(0)
        started = time.monotonic()
        self.call("--lock-timeout-ms", "1000", "put", denied, "k", "{}", rc=1, error="ERR_IO")
        self.assertLess(time.monotonic() - started, 0.5)

    def test_concurrent_writers_with_timeout_all_succeed(self):
        workers = []
        for i in range(8):
            workers.append(sp.Popen(
                [BIN, "--lock-timeout-ms", "10000", "put", self.db, f"k{i}", json.dumps({"n": i})],
                stdout=sp.PIPE, stderr=sp.PIPE))
        for i, proc in enumerate(workers):
            out, err = proc.communicate(timeout=15)
            self.assertEqual((proc.returncode, err), (0, b""), (i, err))
            self.assertEqual(json.loads(out)["id"], f"k{i}")
        report = json.loads(self.call("verify", self.db))
        self.assertTrue(report["ok"])
        self.assertEqual(report["latest_rev"], 8)
        keys = [json.loads(row)["id"] for row in self.call("scan", self.db, "--keys").splitlines()]
        self.assertEqual(sorted(keys), [f"k{i}" for i in range(8)])

    @unittest.skipUnless(LIB.is_file(), "build native bindings before the ABI timeout check")
    def test_python_abi_honors_lock_timeout(self):
        sys.path.insert(0, str(ROOT / "bindings/python"))
        from blooddb import BloodDBError, Database
        self.hold()
        db = Database(self.db, lock_timeout_ms=200)
        started = time.monotonic()
        with self.assertRaises(BloodDBError) as raised:
            db.put("abi", {"n": 1})
        self.assertEqual((raised.exception.status, raised.exception.code), (1, "ERR_IO"))
        self.assertGreaterEqual(time.monotonic() - started, 0.15)
        with self.assertRaises(ValueError):
            Database(self.db, lock_timeout_ms=-1)

    @unittest.skipUnless(LIB.is_file(), "build native bindings before the ABI timeout check")
    def test_c_abi_rejects_overflowing_timeout_values(self):
        import ctypes as c
        lib = c.CDLL(str(LIB))
        lib.blooddb_exec.argtypes = [c.c_char_p, c.c_size_t, c.c_char_p, c.c_size_t,
                                     c.c_uint32, c.c_void_p, c.c_size_t]
        lib.blooddb_exec.restype = c.c_uint64
        lib.blood_thread_enter.restype = c.c_int32
        lib.blood_thread_leave.restype = None
        lib.blood_last_trap_code.restype = c.c_int32
        for value in ("18446744073709551616", "999999999999999999999"):
            argv = json.dumps(["--lock-timeout-ms", value, "status", str(self.db)]).encode()
            out = c.create_string_buffer(65536)
            self.assertEqual(lib.blood_thread_enter(), 0)
            try:
                rc = lib.blooddb_exec(argv, len(argv), b"", 0, 0, out, 65536)
                self.assertEqual(lib.blood_last_trap_code(), 0)
            finally:
                lib.blood_thread_leave()
            status, size = divmod(rc, 1 << 32)
            self.assertEqual(status, 2, out[:size])
            self.assertEqual(json.loads(out[:size])["error"]["code"], "ERR_INVALID_ARG")
