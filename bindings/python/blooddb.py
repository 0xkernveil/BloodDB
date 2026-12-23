"""Small ctypes client for the local BloodDB C ABI. No child processes."""
from __future__ import annotations

import ctypes as c
import json
from pathlib import Path
import sys


class BloodDBError(Exception):
    def __init__(self, status, error):
        self.status = status
        self.error = error
        self.code = error["code"]
        super().__init__(f"{self.code} — {error['message']}")


class ResponseTooLarge(Exception):
    """The operation already ran. A successful write must not be retried."""

    def __init__(self, status, size):
        self.status, self.size = status, size
        super().__init__(f"Completed with status {status}, output needs {size} bytes")


class Database:
    """One native lock per call. Use batch for a series of operations."""

    def __init__(self, path, *, library=None, buffered=False):
        self.path = str(path)
        self.buffered = buffered
        filename = "libblooddb.dylib" if sys.platform == "darwin" else "libblooddb.so"
        default = Path(__file__).resolve().parents[2] / "build" / filename
        self.lib = c.CDLL(str(library or default))
        self.lib.blooddb_exec.argtypes = [c.c_char_p, c.c_size_t, c.c_char_p, c.c_size_t,
                                         c.c_uint32, c.c_void_p, c.c_size_t]
        self.lib.blooddb_exec.restype = c.c_uint64
        self.lib.blood_thread_enter.argtypes = []
        self.lib.blood_thread_enter.restype = c.c_int32
        self.lib.blood_thread_leave.argtypes = []
        self.lib.blood_thread_leave.restype = None
        self.lib.blood_last_trap_code.argtypes = []
        self.lib.blood_last_trap_code.restype = c.c_int32

    def execute(self, command, *args, data=b"", capacity=65536):
        """Return bytes. Arguments are trusted and may name local files."""
        argv = json.dumps([command, self.path, *map(str, args)], ensure_ascii=False).encode()
        out = c.create_string_buffer(capacity)
        if self.lib.blood_thread_enter() != 0:
            raise RuntimeError("Unable to register this thread with the Blood runtime")
        try:
            rc = self.lib.blooddb_exec(argv, len(argv), data, len(data), self.buffered, out, capacity)
            trap = self.lib.blood_last_trap_code()
            if trap:
                raise RuntimeError(f"Blood runtime trap {trap}")
        finally:
            self.lib.blood_thread_leave()
        status, size = divmod(rc, 1 << 32)
        if size > capacity:
            raise ResponseTooLarge(status, size)
        raw = out[:size]
        if status:
            raise BloodDBError(status, json.loads(raw)["error"])
        return raw

    def result(self, command, *args, **kwargs):
        return json.loads(self.execute(command, *args, **kwargs))

    def put(self, key, value, *options):
        if isinstance(value, bytes):
            kind, data = "bytes", value
        elif isinstance(value, str):
            kind, data = "text", value.encode()
        elif isinstance(value, dict):
            kind = "json"
            data = json.dumps(value, allow_nan=False, ensure_ascii=False).encode()
        else:
            raise TypeError("Expected dict, str or bytes")
        return self.result("put", key, "--type", kind, "--stdin", *options, data=data)

    def get(self, key, *options):
        # A get is read-only. Retrying it can observe newer data, so use a
        # snapshot or --commit for repeatable reads.
        try:
            return self.execute("get", key, "--raw", *options)
        except ResponseTooLarge as exc:
            return self.execute("get", key, "--raw", *options, capacity=exc.size)

    def batch(self, edits, *options, capacity=65536):
        """Publish all edits atomically. Do not retry on ResponseTooLarge."""
        rows = (json.dumps(e, allow_nan=False, ensure_ascii=False) for e in edits)
        stream = "\n".join(rows).encode()
        raw = self.execute("batch", "--atomic", *options, data=stream, capacity=capacity)
        return [json.loads(row) for row in raw.splitlines()]

    @staticmethod
    def _embedding(values):
        if isinstance(values, bytes):
            return "--f32le", values
        return "--stdin", json.dumps(list(values), allow_nan=False).encode()

    def put_vector(self, key, values, *options):
        mode, data = self._embedding(values)
        return self.result("vector", "put", key, mode, *options, data=data)

    def search(self, query, *options, limit=10, prefix="", capacity=65536):
        """Pass a stored ID, a sequence of numbers, or packed f32 LE bytes."""
        if isinstance(query, str):
            selection, data = ("--id", query), b""
        else:
            mode, data = self._embedding(query)
            selection = (mode,)
        return self.result("vector", "search", *selection, "--limit", limit, "--prefix", prefix,
                           *options, data=data, capacity=capacity)

    def edges(self, key, *options, capacity=65536):
        raw = self.execute("edge", "list", key, *options, capacity=capacity)
        return [json.loads(line) for line in raw.splitlines()]
