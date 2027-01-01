"""Small ctypes client for the local BloodDB C ABI. No child processes."""
from __future__ import annotations

import ctypes as c
import json
import sys
import threading
from collections.abc import Mapping, Set
from pathlib import Path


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


def _library(library=None):
    name = "libblooddb.dylib" if sys.platform == "darwin" else "libblooddb.so"
    default = Path(__file__).resolve().parents[2] / "build" / name
    lib = c.CDLL(str(library or default))
    lib.blooddb_exec.argtypes = [c.c_char_p, c.c_size_t, c.c_char_p, c.c_size_t,
                                 c.c_uint32, c.c_void_p, c.c_size_t]
    lib.blooddb_exec.restype = c.c_uint64
    lib.blood_thread_enter.argtypes = []
    lib.blood_thread_enter.restype = c.c_int32
    lib.blood_thread_leave.argtypes = []
    lib.blood_thread_leave.restype = None
    lib.blood_last_trap_code.argtypes = []
    lib.blood_last_trap_code.restype = c.c_int32
    if hasattr(lib, "blooddb_open"):
        lib.blooddb_open.argtypes = [c.c_char_p, c.c_size_t, c.c_uint32, c.c_void_p, c.c_size_t]
        lib.blooddb_open.restype = c.c_uint64
        lib.blooddb_handle_exec.argtypes = [c.c_uint64, c.c_char_p, c.c_size_t, c.c_char_p, c.c_size_t,
                                            c.c_void_p, c.c_size_t]
        lib.blooddb_handle_exec.restype = c.c_uint64
        lib.blooddb_close.argtypes = [c.c_uint64, c.c_void_p, c.c_size_t]
        lib.blooddb_close.restype = c.c_uint64
    return lib


def _invoke(lib, call):
    if lib.blood_thread_enter() != 0:
        raise RuntimeError("Unable to register this thread with the Blood runtime")
    try:
        rc = call()
        trap = lib.blood_last_trap_code()
        if trap:
            raise RuntimeError(f"Blood runtime trap {trap}")
        return rc
    finally:
        lib.blood_thread_leave()


def _check_capacity(capacity: object) -> None:
    if type(capacity) is not int or capacity < 0:
        raise ValueError("capacity must be a nonnegative integer")


def _decode(rc, out, capacity):
    status, size = divmod(rc, 1 << 32)
    if size > capacity:
        raise ResponseTooLarge(status, size)
    raw = out[:size]
    if status:
        raise BloodDBError(status, json.loads(raw)["error"])
    return raw


def _suite_data(queries):
    rows = (json.dumps(q, allow_nan=False, ensure_ascii=False, separators=(",", ":")) for q in queries)
    return "\n".join(rows).encode()


class Database:
    """One native lock per call. Use batch for a series of operations."""

    def __init__(self, path, *, library=None, buffered=False, lock_timeout_ms=0):
        if type(lock_timeout_ms) is not int or not 0 <= lock_timeout_ms <= 60000:
            raise ValueError("lock_timeout_ms must be an integer from 0 to 60000")
        self.path = str(path)
        self.buffered = buffered
        self.lock_timeout_ms = lock_timeout_ms
        self.lib = _library(library)

    def execute(self, command, *args, data=b"", capacity=65536):
        """Return bytes. Arguments are trusted and may name local files."""
        _check_capacity(capacity)
        argv_items = [command, self.path, *map(str, args)]
        if self.lock_timeout_ms:
            argv_items = ["--lock-timeout-ms", str(self.lock_timeout_ms), *argv_items]
        argv = json.dumps(argv_items, ensure_ascii=False).encode()
        out = c.create_string_buffer(capacity)
        rc = _invoke(self.lib, lambda: self.lib.blooddb_exec(
            argv, len(argv), data, len(data), self.buffered, out, capacity))
        return _decode(rc, out, capacity)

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

    def bundle_create(self, source, *, base="@", capacity=33554944):
        return self.execute("bundle-create", source, "--base", base, capacity=capacity)

    def bundle_inspect(self, bundle, *, capacity=2097152):
        return self.result("bundle-inspect", data=bundle, capacity=capacity)

    def bundle_apply(self, bundle, *, branch=None, create_branch=None, if_head=None, dry_run=False):
        args = []
        for flag, value in (("--branch", branch), ("--create-branch", create_branch), ("--if-head", if_head)):
            if value is not None:
                args.extend([flag, value])
        if dry_run:
            args.append("--dry-run")
        return self.result("bundle-apply", *args, data=bundle)

    def changes(self, *, branch=None, since=0, prefix="", limit=None, capacity=2097152):
        args = ["--since", since, "--prefix", prefix]
        if branch is not None:
            args.extend(["--branch", branch])
        if limit is not None:
            args.extend(["--limit", limit])
        return [json.loads(row) for row in self.execute("changes", *args, capacity=capacity).splitlines()]

    def blame(self, key, *, branch=None, snapshot=None, commit=None, rev=None, capacity=2097152):
        """Return first-parent provenance of the current top-level JSON fields."""
        if not isinstance(key, str):
            raise TypeError("Expected a string key")
        opts = self._retrieval(branch, snapshot, None, None, commit, None, False)
        if rev is not None:
            opts.extend(["--rev", rev])
        return self.result("blame", key, *opts, capacity=capacity)

    def get_many(self, keys, *, branches=None, branches_prefix=None, limit=None, capacity=65536):
        """Read ordered keys at multiple branch heads in one call, without retries."""
        def listed(items, width):
            if not isinstance(items, (list, tuple)) or not 1 <= len(items) <= 256:
                raise ValueError("Expected a list or tuple of 1 to 256 strings")
            for item in items:
                if (not isinstance(item, str) or not item or "," in item
                        or len(item.encode()) > width):
                    raise ValueError(f"Expected a nonempty string without commas up to {width} bytes")
            return ",".join(items)

        if (branches is None) == (branches_prefix is None):
            raise ValueError("Choose exactly one of branches and branches_prefix")
        if branches is not None:
            args = ["--branches", listed(branches, 96)]
        else:
            if not isinstance(branches_prefix, str):
                raise TypeError("Expected a string prefix")
            if len(branches_prefix.encode()) > 96:
                raise ValueError("Expected a prefix of at most 96 bytes")
            args = ["--branches-prefix", branches_prefix]
        args.extend(["--keys", listed(keys, 256)])
        if limit is not None:
            if type(limit) is not int:
                raise TypeError("Expected an integer limit")
            args.extend(["--limit", limit])
        raw = self.execute("get-many", *args, capacity=capacity)
        return [json.loads(row) for row in raw.splitlines()]

    def batch(self, edits, *options, capacity=65536):
        """Publish all edits atomically. Do not retry on ResponseTooLarge."""
        rows = (json.dumps(e, allow_nan=False, ensure_ascii=False) for e in edits)
        stream = "\n".join(rows).encode()
        raw = self.execute("batch", "--atomic", *options, data=stream, capacity=capacity)
        return [json.loads(row) for row in raw.splitlines()]

    @staticmethod
    def _embedding(values):
        # Iterating a byte buffer would turn each byte into a component.
        # Typed views such as memoryview(array("f")) already yield numbers.
        if (isinstance(values, (bytes, bytearray))
                or isinstance(values, memoryview) and values.format in ("B", "b", "c")):
            return "--f32le", bytes(values)
        if isinstance(values, (str, Mapping, Set)):
            raise TypeError("Expected ordered vector components or packed bytes")
        return "--stdin", json.dumps(list(values), allow_nan=False).encode()

    def put_vector(self, key, values, *options):
        mode, data = self._embedding(values)
        return self.result("vector", "put", key, mode, *options, data=data)

    @staticmethod
    def _where(where):
        if where is None:
            return []
        values = [where] if isinstance(where, str) else where
        if not isinstance(values, (tuple, list)) or not 1 <= len(values) <= 16:
            raise ValueError("where requires 1 to 16 predicates")
        if not all(isinstance(v, str) and v and "\x00" not in v and len(v.encode()) <= 4096 for v in values):
            raise ValueError("Expected nonempty predicates of at most 4096 UTF-8 bytes")
        return [arg for value in values for arg in ("--where", value)]

    @classmethod
    def _retrieval(cls, branch, snapshot, at, rev, commit, where, explain):
        if type(explain) is not bool:
            raise TypeError("explain must be a boolean")
        if any(name is not None and not isinstance(name, str) for name in (branch, snapshot)):
            raise TypeError("Expected string branch and snapshot names")
        args = []
        for flag, name in (("--branch", branch), ("--snapshot", snapshot),
                           ("--at", at), ("--rev", rev), ("--commit", commit)):
            if name is not None:
                if args:
                    raise ValueError("Select one read view")
                args.extend([flag, name])
        if explain:
            args.append("--explain")
        return args + cls._where(where)

    def search(self, query=None, *options, text=None, vector=None, limit=10, prefix="", where=None,
               branch=None, snapshot=None, at=None, rev=None, commit=None, explain=False, capacity=65536):
        """Use text= for BM25, optionally with vector=. Positional queries keep vector search."""
        if not isinstance(prefix, str):
            raise TypeError("Expected a string prefix")
        options += tuple(self._retrieval(branch, snapshot, at, rev, commit, where, explain))
        if text is not None:
            if query is not None or not isinstance(text, str):
                raise TypeError("Pass text as a string without a positional query")
            data = b""
            args = ["--text", text, "--limit", limit, "--prefix", prefix]
            if vector is not None:
                mode, data = self._embedding(vector)
                args.extend(["--vector", mode])
            return self.result("search", *args, *options, data=data, capacity=capacity)
        if query is None or vector is not None:
            raise TypeError("Pass a vector query or use text= for lexical or hybrid search")
        if isinstance(query, str):
            selection, data = ("--id", query), b""
        else:
            mode, data = self._embedding(query)
            selection = (mode,)
        return self.result("vector", "search", *selection, "--limit", limit, "--prefix", prefix,
                           *options, data=data, capacity=capacity)

    def context(self, *, text=None, vector=None, vector_id=None, limit=10, prefix="", where=None,
                branch=None, snapshot=None, at=None, rev=None, commit=None, explain=False,
                hops=1, direction="out", relation=None, max_nodes=64, max_edges=128, capacity=2097152):
        """Rank seeds and expand a bounded graph at one locked view. Filters apply to all nodes."""
        if text is None and vector is None and vector_id is None:
            raise ValueError("Supply text, vector or vector_id")
        if vector is not None and vector_id is not None:
            raise ValueError("Choose vector or vector_id")
        if not isinstance(prefix, str):
            raise TypeError("Expected a string prefix")
        for value in (text, vector_id, relation):
            if value is not None and not isinstance(value, str):
                raise TypeError("Expected string text, vector_id and relation")
        if direction not in ("out", "in", "both"):
            raise ValueError("Unknown direction")
        for n, bound in ((limit, 1024), (hops, 8), (max_nodes, 1024), (max_edges, 4096)):
            if type(n) is not int or not 1 <= n <= bound:
                raise ValueError(f"Expected an integer between 1 and {bound}")
        args = self._retrieval(branch, snapshot, at, rev, commit, where, explain)
        args.extend(["--limit", limit, "--prefix", prefix, "--hops", hops, "--direction", direction,
                     "--max-nodes", max_nodes, "--max-edges", max_edges])
        for flag, value in (("--text", text), ("--id", vector_id), ("--relation", relation)):
            if value is not None:
                args.extend([flag, value])
        data = b""
        if vector is not None:
            mode, data = self._embedding(vector)
            args.extend(["--vector", mode])
        return self.result("context", *args, data=data, capacity=capacity)

    def _ranking(self, op, args, text, vector, prefix, where, capacity):
        if not isinstance(text, str) or not isinstance(prefix, str):
            raise TypeError("Expected text and prefix strings")
        args.extend(["--text", text, "--prefix", prefix, *self._where(where)])
        data = b""
        if vector is not None:
            mode, data = self._embedding(vector)
            args.extend(["--vector", mode])
        return self.result(op, *args, data=data, capacity=capacity)

    def search_diff(self, from_view, to_view, *, text, vector=None, limit=10, prefix="", where=None,
                    capacity=2097152):
        if not isinstance(from_view, str) or not isinstance(to_view, str):
            raise TypeError("Expected string view selectors")
        args = ["--from", from_view, "--to", to_view, "--limit", limit]
        return self._ranking("search-diff", args, text, vector, prefix, where, capacity)

    def bisect(self, *, text, expect, top, vector=None, branch=None, from_rev=None, to_rev=None,
               prefix="", where=None, max_steps=256, capacity=2097152):
        if not isinstance(expect, str) or (branch is not None and not isinstance(branch, str)):
            raise TypeError("Expected a string ID and branch name")
        args = ["--expect", expect, "--top", top, "--max-steps", max_steps]
        for key, value in (("--from", from_rev), ("--to", to_rev), ("--branch", branch)):
            if value is not None:
                args.extend([key, value])
        return self._ranking("bisect", args, text, vector, prefix, where, capacity)

    def eval(self, queries, *, compare, k=10, prefix="", where=None, fail_on_regression=False, capacity=2097152):
        if not isinstance(compare, (list, tuple)) or len(compare) != 2:
            raise ValueError("Expected two view selectors")
        if not isinstance(prefix, str) or not all(isinstance(view, str) for view in compare):
            raise TypeError("Expected string view selectors and prefix")
        if type(fail_on_regression) is not bool:
            raise TypeError("fail_on_regression must be a boolean")
        args = ["--suite-stdin", "--compare", *compare, "--k", k, "--prefix", prefix, *self._where(where)]
        if fail_on_regression:
            args.append("--fail-on-regression")
        data = _suite_data(queries)
        return self.result("eval", *args, data=data, capacity=capacity)

    @staticmethod
    def _repeat(flag, values):
        if values is None:
            return []
        if not isinstance(values, (tuple, list)) or not values or not all(isinstance(v, str) and v for v in values):
            raise ValueError(f"{flag} requires a nonempty list of strings")
        if flag in ("--only", "--exclude"):
            return [f"{flag}={value}" for value in values]
        return [arg for value in values for arg in (flag, value)]

    @classmethod
    def _merge_flags(cls, json_fields, only, exclude, assertions, unique_relations,
                     disjoint_relations, no_dangling_edges, atomic_prefixes):
        if only is not None and exclude is not None:
            raise ValueError("Choose only or exclude")
        args = cls._repeat("--only", only) + cls._repeat("--exclude", exclude)
        for flag, enabled in (("--json-fields", json_fields), ("--no-dangling-edges", no_dangling_edges)):
            if type(enabled) is not bool:
                raise TypeError(f"{flag} expects a boolean")
            if enabled:
                args.append(flag)
        for flag, values, width in (("--assert", assertions, 4096), ("--unique-relation", unique_relations, 256),
                                    ("--disjoint-relations", disjoint_relations, 513),
                                    ("--atomic-prefix", atomic_prefixes, 256)):
            if values is None:
                continue
            if isinstance(values, str):
                values = [values]
            if not isinstance(values, (list, tuple)) or not 1 <= len(values) <= 16:
                raise ValueError(f"{flag} requires 1 to 16 strings")
            for item in values:
                if not isinstance(item, str) or not item or "\0" in item or len(item.encode()) > width:
                    raise ValueError(f"Invalid {flag} operand")
                args.append(f"{flag}={item}")
        return args

    @staticmethod
    def _gate_data(args, queries):
        if queries is None:
            return b""
        if not isinstance(queries, (list, tuple)) or not 1 <= len(queries) <= 256:
            raise ValueError("eval_suite requires 1 to 256 queries")
        args.extend(["--eval-suite", "-"])
        return _suite_data(queries)

    def review(self, source, *, into=None, protect=None, json_fields=False, only=None, exclude=None,
               assertions=None, unique_relations=None, disjoint_relations=None, no_dangling_edges=False,
               eval_suite=None, atomic_prefixes=None, overlap_threshold=None, capacity=2097152):
        args = self._merge_flags(json_fields, only, exclude, assertions, unique_relations,
                                 disjoint_relations, no_dangling_edges, atomic_prefixes)
        if not isinstance(source, str) or (into is not None and not isinstance(into, str)):
            raise TypeError("Expected string source and target branch names")
        if into is not None:
            args.extend(["--into", into])
        if overlap_threshold is not None:
            if type(overlap_threshold) not in (int, float) or not 0 < overlap_threshold <= 1:
                raise ValueError("overlap_threshold must be in (0, 1]")
            args.extend(["--overlap-threshold", str(overlap_threshold)])
        data = self._gate_data(args, eval_suite)
        return self.result("review", source, *args, *self._repeat("--protect", protect), data=data, capacity=capacity)

    def merge(self, source, *, branch=None, preview=False, json_fields=False, only=None, exclude=None,
              assertions=None, unique_relations=None, disjoint_relations=None, no_dangling_edges=False,
              eval_suite=None, atomic_prefixes=None, if_head=None, if_source_head=None, base=None, capacity=2097152):
        args = self._merge_flags(json_fields, only, exclude, assertions, unique_relations,
                                 disjoint_relations, no_dangling_edges, atomic_prefixes)
        if not isinstance(source, str) or (branch is not None and not isinstance(branch, str)):
            raise TypeError("Expected string source and target branch names")
        if type(preview) is not bool:
            raise TypeError("preview must be a boolean")
        if preview:
            args.append("--preview")
        for key, value in (("--branch", branch), ("--if-head", if_head),
                           ("--if-source-head", if_source_head), ("--base", base)):
            if value is not None:
                args.extend([key, value])
        data = self._gate_data(args, eval_suite)
        return self.result("merge", source, *args, data=data, capacity=capacity)

    def edges(self, key, *options, capacity=65536):
        raw = self.execute("edge", "list", key, *options, capacity=capacity)
        return [json.loads(line) for line in raw.splitlines()]


class Session(Database):
    """Reusable native handle. Each command still locks, then releases the file."""

    def __init__(self, path, *, library=None, buffered=False, lock_timeout_ms=0):
        super().__init__(path, library=library, buffered=buffered, lock_timeout_ms=lock_timeout_ms)
        if not hasattr(self.lib, "blooddb_open"):
            raise RuntimeError("This BloodDB library does not export session handles")
        self.handle = 0
        self._lock = threading.Lock()
        self._output = None
        out = c.create_string_buffer(4096)
        encoded = self.path.encode()
        rc = _invoke(self.lib, lambda: self.lib.blooddb_open(
            encoded, len(encoded), int(self.buffered), out, 4096))
        status, size = divmod(rc, 1 << 32)
        if status:
            raise BloodDBError(status, json.loads(out[:size])["error"])
        self.handle = size

    def execute(self, command, *args, data=b"", capacity=65536):
        """Return bytes. Arguments are trusted and may name local files."""
        with self._lock:
            if not self.handle:
                raise BloodDBError(2, {"code": "ERR_INVALID_ARG", "message": "Session is closed"})
            _check_capacity(capacity)
            argv_items = [command, self.path, *map(str, args)]
            if self.lock_timeout_ms:
                argv_items = ["--lock-timeout-ms", str(self.lock_timeout_ms), *argv_items]
            argv = json.dumps(argv_items, ensure_ascii=False).encode()
            # The lock covers both the ABI call and the copy in _decode.
            # Honor a smaller requested capacity even with a larger buffer.
            out = self._output
            if out is None or c.sizeof(out) < capacity:
                out = c.create_string_buffer(capacity)
                if capacity <= 2 * 1024 * 1024:
                    self._output = out
            rc = _invoke(self.lib, lambda: self.lib.blooddb_handle_exec(
                self.handle, argv, len(argv), data, len(data), out, capacity))
            return _decode(rc, out, capacity)

    def close(self):
        with self._lock:
            handle, self.handle = getattr(self, "handle", 0), 0
            self._output = None
            if not handle:
                return
            out = c.create_string_buffer(4096)
            rc = _invoke(self.lib, lambda: self.lib.blooddb_close(handle, out, 4096))
            status, size = divmod(rc, 1 << 32)
            if status:
                raise BloodDBError(status, json.loads(out[:size])["error"])

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
