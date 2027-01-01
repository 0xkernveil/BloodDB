#!/usr/bin/env python3
"""Local BloodDB MCP server. Only newline-delimited JSON-RPC goes to stdout."""
from __future__ import annotations

import argparse
import atexit
from collections import OrderedDict, deque
import json
import math
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import time

from blooddb_tools import InvalidInput, NegativeZero, NumberToken, catalog, command, encode, validate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bindings/python"))
from blooddb import BloodDBError, Database, ResponseTooLarge, Session  # noqa: E402

MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2024-11-05")
NS = "io.modelcontextprotocol/"
INFO = {"name": "blooddb", "version": "0.10.0-dev"}
CAPABILITIES = {"tools": {}}
CACHE = {"cacheScope": "private", "ttlMs": 0}
MAX_FRAME = 4 * 1024 * 1024
MAX_OUTPUT = 2 * 1024 * 1024


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def check_length(token):
    if len(token) > 128:
        raise ValueError("JSON number exceeds 128 characters")


def bounded_int(token):
    check_length(token)
    return NegativeZero() if token == "-0" else int(token)


def finite_number(token):
    check_length(token)
    number = float(token)
    if not math.isfinite(number):
        raise ValueError("Non-finite number")
    if number == 0 and any(c in "123456789" for c in token.lower().partition("e")[0]):
        raise ValueError("JSON number underflow")
    # Use binary64 only for validation. Blood compares the original spelling.
    return NumberToken(token)


def decode(raw):
    # Reject ambiguous objects, invalid UTF-8 and non-JSON numeric extensions.
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object,
                      parse_int=bounded_int, parse_float=finite_number, parse_constant=finite_number)


def database_path(root, filename, pinned):
    if filename is None:
        filename = pinned
    # Stay in a single trusted directory. No model-specified parent directories,
    # even if a symlink happens to resolve back inside the root.
    if (not filename or Path(filename).name != filename or "\\" in filename
            or not filename.isprintable() or filename.startswith((".", "-", "~"))
            or Path(filename).suffix != ".bdb" or len(filename.encode()) > 255
            or (pinned and filename != pinned)):
        raise InvalidInput("Expected a permitted .bdb filename without a directory")
    path = root / filename
    try:
        info = path.lstat()
    except FileNotFoundError:
        return path
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise InvalidInput("Database must be a regular file without links")
    return path


class Engine:
    """Choose a backend before execution. Never replay a failed or oversized write."""

    MAX_SESSIONS = 32

    def __init__(self, mode, cli, library, lock_timeout_ms=0):
        if type(lock_timeout_ms) is not int or not 0 <= lock_timeout_ms <= 60000:
            raise InvalidInput("lock timeout must be an integer from 0 to 60000")
        self.cli = cli.resolve()
        self.library = library
        self.lock_timeout_ms = lock_timeout_ms
        self.native = mode != "cli"
        self.sessions = OrderedDict()
        self._pool_lock = threading.Lock()
        if self.native:
            try:
                # The constructor binds symbols only. No database is opened.
                Database("", library=library)
            except (OSError, AttributeError):
                if mode == "native":
                    raise InvalidInput("Cannot load BloodDB library. Run make bindings.")
                self.native = False
        if not self.native and not self.cli.is_file():
            raise InvalidInput("Cannot find BloodDB CLI. Run make build or make bindings.")
        atexit.register(self.close)

    def close(self):
        with self._pool_lock:
            while self.sessions:
                self._drop(next(iter(self.sessions)))

    def _session(self, path):
        key = str(path)
        session = self.sessions.get(key)
        if session is not None:
            self.sessions.move_to_end(key)
            return session
        if len(self.sessions) >= self.MAX_SESSIONS:
            self._drop(next(iter(self.sessions)))
        session = Session(path, library=self.library, lock_timeout_ms=self.lock_timeout_ms)
        self.sessions[key] = session
        return session

    def _drop(self, path):
        session = self.sessions.pop(str(path), None)
        if session is not None:
            try:
                session.close()
            except (BloodDBError, OSError, RuntimeError):
                pass

    def execute(self, path, argv, data):
        op, *args = argv
        if self.native:
            # A handle must not be evicted during a call. Even if the worker
            # committed before a trap or an oversized reply, never replay it.
            # Only a subsequent client operation may open a fresh handle.
            with self._pool_lock:
                session = self._session(path)
                try:
                    return session.execute(op, *args, data=data, capacity=MAX_OUTPUT)
                except Exception:
                    self._drop(path)
                    raise
        # Bound Python memory even for a long history. TemporaryFile is private
        # and unlinked on POSIX. Keep diagnostics separate from partial results.
        cli = [self.cli]
        if self.lock_timeout_ms:
            cli.extend(["--lock-timeout-ms", str(self.lock_timeout_ms)])
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as diagnostic:
            proc = subprocess.run([*cli, op, path, *args], input=data, timeout=60,
                                  stdout=output, stderr=diagnostic)
            stream = diagnostic if proc.returncode else output
            size = stream.tell()
            if size > MAX_OUTPUT:
                raise ResponseTooLarge(proc.returncode, size)
            stream.seek(0)
            raw = stream.read()
        if proc.returncode:
            raise BloodDBError(proc.returncode, decode(raw)["error"])
        return raw


class RPCError(Exception):
    def __init__(self, code, message, **data):
        self.error = {"code": code, "message": message}
        if data:
            self.error["data"] = data


def tool_result(value, failed=False):
    return {"content": [{"type": "text", "text": encode(value)}],
            "structuredContent": value, "isError": failed}


def failure(code, message, **details):
    return tool_result({"error": {"code": code, "message": message, **details}}, True)


class Server:
    def __init__(self, engine, root, pinned, read_only=False):
        self.engine, self.root, self.pinned = engine, root, pinned
        self.tools = {name: tool for name, tool in catalog(pinned).items()
                      if (not read_only or tool["annotations"]["readOnlyHint"])
                      and (pinned or not name.startswith("blooddb_bundle_"))}
        self.legacy = None
        self.recent = deque()

    def call(self, name, args):
        now = time.monotonic()
        while self.recent and self.recent[0] <= now - 1:
            self.recent.popleft()
        if len(self.recent) >= 100:
            return failure("ERR_RATE_LIMIT", "Limit of 100 tool calls per second. Try later.")
        self.recent.append(now)
        try:
            validate(args, self.tools[name]["inputSchema"])
            path = database_path(self.root, args.get("db"), self.pinned)
            argv, data, rows = command(name, args)
            raw = self.engine.execute(path, argv, data)
            value = {rows: [decode(line) for line in raw.split(b"\n") if line]} if rows else decode(raw)
            return tool_result(value)
        except InvalidInput as exc:
            return failure("ERR_INVALID_ARG", str(exc))
        except BloodDBError as exc:
            return tool_result({"error": exc.error, "status": exc.status}, True)
        except ResponseTooLarge as exc:
            return failure("ERR_RESPONSE_TOO_LARGE", "Command ran. Do not retry writes. "
                           "Use the CLI for large responses.", status=exc.status, size=exc.size)
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            return failure("ERR_BACKEND", "Cannot confirm the result. Check status and verify "
                           "before retrying a write.")

    def dispatch(self, method, params):
        meta = params.get("_meta", {})
        if not isinstance(meta, dict):
            raise RPCError(-32602, "Invalid _meta")
        modern = NS + "protocolVersion" in meta
        if modern:
            version = meta[NS + "protocolVersion"]
            if version != MODERN:
                raise RPCError(-32022, "Unsupported protocol version",
                               supported=[MODERN], requested=version)
            if not isinstance(meta.get(NS + "clientCapabilities"), dict):
                raise RPCError(-32602, "Missing client capabilities")
        elif method == "initialize":
            version = params.get("protocolVersion")
            if not isinstance(version, str):
                raise RPCError(-32602, "Expected protocolVersion")
            self.legacy = version if version in LEGACY else LEGACY[0]
            return {"protocolVersion": self.legacy, "serverInfo": INFO, "capabilities": CAPABILITIES}
        elif not self.legacy and method != "ping":
            raise RPCError(-32600, "Initialize first or provide MCP request metadata")

        if method == "ping" and not modern:
            result = {}
        elif method == "server/discover" and modern:
            result = {"supportedVersions": [MODERN], "capabilities": CAPABILITIES, **CACHE}
        elif method == "tools/list":
            if params.get("cursor") is not None:
                raise RPCError(-32602, "Unknown cursor")
            result = {"tools": list(self.tools.values())}
            if modern:
                result.update(CACHE)
        elif method == "tools/call":
            name, args = params.get("name"), params.get("arguments", {})
            if not isinstance(name, str) or name not in self.tools:
                raise RPCError(-32602, "Unknown tool")
            if not isinstance(args, dict):
                raise RPCError(-32602, "Expected an arguments object")
            result = self.call(name, args)
            if not modern and self.legacy == "2024-11-05":
                result.pop("structuredContent")
        else:
            raise RPCError(-32601, "Method not found")
        if modern:
            result["resultType"] = "complete"
            result["_meta"] = {NS + "serverInfo": INFO}
        return result

    def respond(self, raw):
        response = {"jsonrpc": "2.0", "id": None}
        try:
            if len(raw) > MAX_FRAME:
                raise RPCError(-32600, "Request exceeds 4 MiB")
            try:
                request = decode(raw)
                # json.loads permits lone escaped surrogates. Reject them before
                # using an ID, constructing argv, or executing a write.
                encode(request).encode()
            except (ValueError, RecursionError):
                raise RPCError(-32700, "Parse error")
            if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
                    or not isinstance(request.get("method"), str)
                    or "result" in request or "error" in request):
                raise RPCError(-32600, "Invalid request")
            if "id" not in request:
                return None  # Notifications cannot trigger writes.
            if type(request["id"]) not in (str, int, NegativeZero):
                raise RPCError(-32600, "Invalid request id")
            response["id"] = request["id"]
            params = request.get("params", {})
            if not isinstance(params, dict):
                raise RPCError(-32602, "Expected an object for params")
            response["result"] = self.dispatch(request["method"], params)
        except RPCError as exc:
            response["error"] = exc.error
        except Exception:
            # Do not expose paths, contents or tracebacks to the client.
            response["error"] = {"code": -32603, "message": "Internal error. Check state before retrying."}
        return response

    def serve(self, source, sink):
        while raw := source.readline(MAX_FRAME + 1):
            if len(raw) > MAX_FRAME and not raw.endswith(b"\n"):
                while tail := source.readline(65536):
                    if tail.endswith(b"\n"):
                        break
            reply = self.respond(raw)
            if reply is not None:
                sink.write(encode(reply).encode() + b"\n")
                sink.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--db", type=Path, help="Pin one .bdb path (parent must exist).")
    scope.add_argument("--root", type=Path, help="Allow .bdb filenames here (default: cwd).")
    parser.add_argument("--backend", choices=("auto", "native", "cli"), default="auto")
    parser.add_argument("--cli", type=Path, default=ROOT / "build/blooddb")
    parser.add_argument("--library", type=Path, help="Trusted local libblooddb path.")
    parser.add_argument("--lock-timeout-ms", type=int, default=0,
                        help="Wait up to N milliseconds for a contended advisory lock (0-60000, default 0).")
    parser.add_argument("--read-only", action="store_true", help="Expose only read-only tools.")
    opts = parser.parse_args()
    pinned = opts.db.name if opts.db else None
    root = (opts.db.parent if opts.db else opts.root or Path.cwd()).resolve()
    if not root.is_dir():
        parser.error("Database directory does not exist")
    try:
        if opts.db:
            database_path(root, pinned, pinned)
        engine = Engine(opts.backend, opts.cli, opts.library.resolve() if opts.library else None,
                        opts.lock_timeout_ms)
    except (InvalidInput, OSError) as exc:
        parser.error(str(exc))
    try:
        Server(engine, root, pinned, opts.read_only).serve(sys.stdin.buffer, sys.stdout.buffer)
    except BrokenPipeError:
        pass


if __name__ == "__main__":
    main()
