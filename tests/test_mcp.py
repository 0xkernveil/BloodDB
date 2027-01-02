"""Black-box stdio transport, safety checks and native/CLI BloodDB workflows."""
import fcntl
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "mcp/blooddb_mcp.py"
CLI = Path(os.environ.get("BLOODDB_BIN", ROOT / "build/blooddb")).resolve()
LIB = ROOT / ("build/libblooddb.dylib" if sys.platform == "darwin" else "build/libblooddb.so")
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {}}
TOOLS = ("init status snapshot_create branch_create branch_list branch_delete put get get_many history blame "
         "delete batch_atomic bundle_create bundle_inspect bundle_apply changes diff review search_diff bisect eval merge restore vector_put vector_search search context edge_put edge_list verify")


def line(value):
    return json.dumps(value, ensure_ascii=False).encode() + b"\n"


class StdioCase(unittest.TestCase):
    binary = os.environ.get("BLOODDB_MCP_SERVER") == "binary"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "agent demo.bdb"
        self.serial = 0

    def start(self, *args, initialize=True, env=None, cli=CLI):
        # Directory routing, shared-library loading and wrapper fault injection
        # belong to the Python adapter. The binary always pins a single file.
        if self.binary and "--db" in args and env is None:
            argv = [CLI, "mcp", "--db", args[args.index("--db") + 1]]
            env = {**os.environ, "PATH": ""}
            if "--read-only" in args:
                argv.append("--read-only")
        else:
            argv = [sys.executable, "-B", SERVER, "--cli", cli, *args]
        self.proc = subprocess.Popen(argv, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, cwd=self.root)
        self.addCleanup(self.finish, self.proc)
        if initialize:
            self.initialize()

    def finish(self, proc):
        proc.stdin.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            self.fail("Server failed to exit on EOF")
        finally:
            extra, errors = proc.stdout.read(), proc.stderr.read()
            proc.stdout.close()
            proc.stderr.close()
        self.assertEqual((proc.returncode, extra, errors), (0, b"", b""))

    def send(self, raw):
        self.proc.stdin.write(raw)
        self.proc.stdin.flush()

    def read(self, raw):
        self.send(raw)
        self.assertTrue(select.select([self.proc.stdout], [], [], 10)[0], "No MCP reply")
        reply = json.loads(self.proc.stdout.readline())
        self.assertEqual(reply["jsonrpc"], "2.0")
        return reply

    def rpc(self, method, params=None, error=None):
        self.serial += 1
        request = {"jsonrpc": "2.0", "id": self.serial, "method": method}
        if params is not None:
            request["params"] = params
        reply = self.read(line(request))
        self.assertEqual(reply["id"], self.serial)
        if error is not None:
            self.assertEqual(reply["error"]["code"], error, reply)
            return reply["error"]
        self.assertIn("result", reply)
        return reply["result"]

    def initialize(self, version="2025-11-25"):
        reply = self.rpc("initialize", {"protocolVersion": version, "capabilities": {},
                                        "clientInfo": {"name": "tests", "version": "1"}})
        self.assertIn("tools", reply["capabilities"])
        self.assertEqual(reply["serverInfo"]["name"], "blooddb")
        self.send(line({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        return reply["protocolVersion"]

    def call(self, tool, error=None, **args):
        reply = self.rpc("tools/call", {"name": "blooddb_" + tool, "arguments": args})
        result = reply["structuredContent"]
        self.assertEqual(reply["isError"], error is not None, result)
        self.assertEqual(json.loads(reply["content"][0]["text"]), result)
        if error:
            self.assertEqual(result["error"]["code"], error, result)
            return result["error"]
        return result


@unittest.skipUnless(CLI.is_file(), "make build first")
class Protocol(StdioCase):
    def test_get_many_read_only_schema_and_rejection_before_dispatch(self):
        if self.binary:
            self.start("--db", self.db)
        else:
            self.start("--root", self.root)
        tools = self.rpc("tools/list")["tools"]
        tool, = [item for item in tools if item["name"] == "blooddb_get_many"]
        self.assertEqual(tool["annotations"], dict(readOnlyHint=True, openWorldHint=False, destructiveHint=False))
        schema = tool["inputSchema"]
        self.assertEqual(set(schema["required"]), {"keys"} if self.binary else {"keys", "db"})
        self.assertEqual([s["required"] for s in schema["oneOf"]], [["branches"], ["branches_prefix"]])
        for choice in schema["oneOf"]:
            self.assertIn(choice["required"][0], choice["properties"])
        for field in ("keys", "branches"):
            self.assertTrue(schema["properties"][field]["uniqueItems"])
            self.assertEqual(schema["properties"][field]["maxItems"], 256)
        valid = dict(branches=["main"], keys=["meta"])
        if not self.binary:
            self.call("get_many", error="ERR_INVALID_ARG", **valid)
        cases = [{}, {"keys": ["meta"]}, {"branches": ["main"]}, {**valid, "branches_prefix": ""},
                 {**valid, "snapshot": "base"}, {**valid, "branch": "main"}, {**valid, "path": "a.bdb"}]
        for field in ("keys", "branches"):
            for bad in (None, "main", [], [False], [{}], [""], ["a,b"], ["a", "a"], ["a\0b"],
                        ["a\r"], ["a\n"], ["é" * 129], [str(i) for i in range(257)]):
                cases.append({**valid, field: bad})
        cases += [{**valid, "branches": [s]} for s in ("a:b", "é" * 49)]
        cases += [dict(keys=["meta"], branches_prefix=s) for s in ("a:b", "a\0", "\n", "é" * 49, 1, None)]
        cases += [{**valid, "limit": n} for n in (False, 1.5, 0, -1, 65537, "1")]
        # A dispatched command would return ERR_IO because the database does not exist.
        for args in cases:
            with self.subTest(args=args):
                self.call("get_many", error="ERR_INVALID_ARG", db=self.db.name, **args)
        self.assertFalse(self.db.exists())

    def test_pinned_catalog_matches_source(self):
        from mcp.blooddb_tools import catalog
        self.start("--db", self.db)
        self.assertEqual(self.rpc("tools/list")["tools"], list(catalog(True).values()))
        self.call("init")
        os.link(self.db, self.root / "other.bdb")
        self.call("status", "ERR_INVALID_ARG")
        (self.root / "other.bdb").unlink()
        self.call("status")
        self.db.rename(self.root / "target.bdb")
        self.db.symlink_to(self.root / "target.bdb")
        self.call("status", "ERR_INVALID_ARG")

    def test_read_only(self):
        subprocess.check_call([CLI, "init", self.db], stdout=subprocess.DEVNULL)
        self.start("--db", self.db, "--read-only")
        listing = self.rpc("tools/list")["tools"]
        self.assertTrue(all(tool["annotations"]["readOnlyHint"] for tool in listing))
        self.assertIn("blooddb_changes", [t["name"] for t in listing])
        self.rpc("tools/call", {"name": "blooddb_put", "arguments": {"id": "a", "text": "no"}}, -32602)
        self.assertEqual(self.call("status")["commit"], 0)

    def test_modern_per_request_version_and_discovery(self):
        self.start("--db", self.db, initialize=False)
        self.rpc("tools/list", error=-32600)
        meta = {**META, "io.modelcontextprotocol/protocolVersion": "2099-01-01"}
        unsupported = self.rpc("server/discover", {"_meta": meta}, -32022)
        self.assertIn("2026-07-28", unsupported["data"]["supported"])
        result = self.rpc("server/discover", {"_meta": META})
        self.assertEqual(result["supportedVersions"], ["2026-07-28"])
        self.assertEqual(result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"], "blooddb")
        self.assertIn("tools", result["capabilities"])
        self.assertEqual(result["cacheScope"], "private")
        self.rpc("ping", {"_meta": META}, -32601)  # removed in 2026-07-28
        listing = self.rpc("tools/list", {"_meta": META})
        self.assertEqual(listing["resultType"], "complete")
        self.assertEqual(listing["_meta"], result["_meta"])
        self.assertEqual(listing["ttlMs"], 0)
        self.assertEqual({t["name"] for t in listing["tools"]}, {"blooddb_" + k for k in TOOLS.split()})
        for tool in listing["tools"]:
            schema = tool["inputSchema"]
            self.assertFalse(schema["additionalProperties"])
            self.assertNotIn("db", schema["required"])
        call = {"name": "blooddb_init"}
        self.rpc("tools/call", call, -32600)  # discovery does not create a session
        self.assertFalse(self.db.exists())
        created = self.rpc("tools/call", {**call, "_meta": META})
        self.assertFalse(created["isError"])
        self.assertEqual(created["_meta"], result["_meta"])
        self.assertEqual(created["resultType"], "complete")

    def test_legacy_errors_notifications_and_recovery(self):
        self.start("--db", self.db, initialize=False)
        self.assertEqual(self.initialize("2099-01-01"), "2025-11-25")
        self.assertEqual(self.rpc("ping"), {})
        self.rpc("no-such-method", error=-32601)
        self.rpc("tools/list", {"cursor": "bogus"}, -32602)
        self.rpc("tools/call", {"name": "blooddb_shell"}, -32602)
        self.rpc("tools/call", {"name": "blooddb_status", "arguments": []}, -32602)
        self.rpc("tools/call", [], -32602)
        for bad in (b"not-json", b"\xff", b'{"a":1,"a":2}', b'{"a":1e9999}', b'{"id":"\\ud800"}'):
            self.assertEqual(self.read(bad + b"\n")["error"]["code"], -32700)
        for bad in ([], 1, {"method": "ping"}, {"jsonrpc": "2.0", "id": True, "method": "ping"}):
            self.assertEqual(self.read(line(bad))["error"]["code"], -32600)
        self.send(line({"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "blooddb_init"}}))
        self.send(line({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 2}}))
        self.assertEqual(self.read(b'{"jsonrpc":"2.0","id":"abc","method":"ping"}\r\n')["id"], "abc")
        self.assertFalse(self.db.exists())
        self.assertEqual(self.read(b"x" * (4 * 1024**2 + 20) + b"\n")["error"]["code"], -32600)
        self.assertEqual(self.rpc("ping"), {})
        self.call("init")
        self.call("put", id="a", text="safe\n--file")
        self.assertEqual(self.call("get", id="a")["text"], "safe\n--file")

    def test_march_batch_protocol_negotiates_supported_version_without_writes(self):
        self.start("--db", self.db, initialize=False)
        self.assertEqual(self.initialize("2025-03-26"), "2025-11-25")
        batch = [{"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                  "params": {"name": "blooddb_init"}},
                 {"jsonrpc": "2.0", "id": 3, "method": "ping"}]
        reply = self.read(line(batch))
        self.assertEqual((reply["id"], reply["error"]["code"]), (None, -32600))
        self.assertFalse(self.db.exists())
        self.assertEqual(self.rpc("ping"), {})

    def test_june_protocol_accepts_single_requests(self):
        self.start("--db", self.db, initialize=False)
        self.assertEqual(self.initialize("2025-06-18"), "2025-06-18")
        self.assertEqual(self.call("init"), {"latest_rev": 0})

    def test_auto_fallback_and_legacy_text_reply(self):
        self.start("--db", self.db, "--library", self.root / "missing", initialize=False)
        self.assertEqual(self.initialize("2024-11-05"), "2024-11-05")
        result = self.rpc("tools/call", {"name": "blooddb_init"})
        self.assertNotIn("structuredContent", result)
        self.assertEqual(json.loads(result["content"][0]["text"]), {"latest_rev": 0})
        self.assertTrue(self.db.is_file())

    def test_require_native_fails_before_cli_or_database_access(self):
        proc = subprocess.run([sys.executable, "-B", SERVER, "--db", self.db, "--cli", CLI,
                               "--backend", "native", "--library", self.root / "missing"],
                              input=b"", capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, b"")
        self.assertIn(b"Cannot load BloodDB library", proc.stderr)
        self.assertFalse(self.db.exists())

    def test_lost_cli_result_is_not_replayed(self):
        # The real CLI commits. A transport error then hides its response.
        # Inspect history independently to catch an accidental write retry.
        wrapper = self.root / "drop-response"
        wrapper.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = put ]; then\n"
            "  \"$BLOODDB_TEST_CLI\" \"$@\" >/dev/null || exit $?\n"
            "  exit 1\n"
            "fi\n"
            "exec \"$BLOODDB_TEST_CLI\" \"$@\"\n"
        )
        wrapper.chmod(0o700)
        self.start("--db", self.db, "--backend", "cli", cli=wrapper,
                   env={**os.environ, "BLOODDB_TEST_CLI": str(CLI)})
        self.call("init")
        self.call("put", id="a", text="once", error="ERR_BACKEND")
        rows = json.loads(subprocess.check_output([CLI, "history", self.db, "a"]))["revisions"]
        self.assertEqual([row["text"] for row in rows], ["once"])
        self.assertEqual(self.call("verify")["latest_rev"], 1)

    def test_per_call_scope_and_link_rejection(self):
        self.start("--root", self.root)
        for tool in self.rpc("tools/list")["tools"]:
            self.assertIn("db", tool["inputSchema"]["required"])
        self.call("init", error="ERR_INVALID_ARG")
        for bad in ("", "evil", ".git.bdb", "../evil.bdb", str(self.db), "a/b.bdb",
                    "a\\b.bdb", "a\x00.bdb", "bad\n.bdb", "--file.bdb", "x.db"):
            self.call("init", db=bad, error="ERR_INVALID_ARG")
        self.assertEqual(list(self.root.iterdir()), [])
        self.call("init", db=self.db.name)
        self.call("init", db="other.bdb", memory=True)
        self.assertTrue(self.call("status", db="other.bdb")["memory"])
        self.assertFalse(self.call("status", db=self.db.name)["memory"])
        (self.root / "link.bdb").symlink_to(self.db)
        (self.root / "dir.bdb").mkdir()
        os.mkfifo(self.root / "pipe.bdb")
        os.link(self.db, self.root / "hard.bdb")
        for name in ("link.bdb", "dir.bdb", "pipe.bdb", "hard.bdb", self.db.name):
            self.call("status", db=name, error="ERR_INVALID_ARG")

    def test_invalid_inputs_cannot_write(self):
        self.start("--db", self.db)
        self.call("init", db="other.bdb", error="ERR_INVALID_ARG")
        self.call("init", memory=1, error="ERR_INVALID_ARG")
        self.call("init", db=self.db.name)
        self.call("init", error="ERR_ALREADY_EXISTS")
        before = self.db.read_bytes()
        for op, args in [
            ("put", {"id": "a", "file": "secret"}),
            ("put", {"id": "a", "doc": {}, "base64": ""}),
            ("put", {"id": "a", "doc": [], "if_head": False}),
            ("put", {"id": "a", "text": "", "if_head": False}),
            ("put", {"id": "a", "base64": "!!"}),
            ("put", {"id": "bad\n", "text": ""}),
            ("get", {"id": "a", "branch": "main", "commit": 0}),
            ("restore", {"id": "a", "rev": 0}),
            ("branch_create", {"name": "a", "from": "main", "snapshot": "a"}),
            ("batch_atomic", {"edits": []}),
            ("batch_atomic", {"edits": [{"op": "import", "id": "a"}]}),
            ("batch_atomic", {"edits": [{"op": "put", "id": "a", "doc": {}, "path": "b"}]}),
            ("batch_atomic", {"edits": [{"op": "put", "id": "a"}]}),
            ("search", {"text": "query", "at": 1, "snapshot": "a"}),
            ("search", {"text": "query", "vector": [True]}),
            ("vector_search", {"query": [True]}),
            ("vector_search", {"query": [1], "limit": 1025}),
            ("merge", {"source": "a", "if_head": 0}),
        ]:
            with self.subTest(op=op, args=args):
                self.call(op, error="ERR_INVALID_ARG", **args)
        self.call("vector_put", id="a", vector=[1], error="ERR_MEMORY_DISABLED")
        self.assertEqual(before, self.db.read_bytes())


class Workflows(StdioCase):
    def setUp(self):
        super().setUp()
        self.start("--db", self.db, "--backend", "cli")
        self.call("init", memory=True)

    def test_failed_input_then_external_writer(self):
        self.call("put", id="a", text="before")
        self.call("put", "ERR_HEAD_CHANGED", id="a", text="stale", if_head=0)
        self.call("put", id="a", text="next")
        self.assertEqual(subprocess.check_output([CLI, "get", self.db, "a", "--raw"]), b"next")
        subprocess.check_output([CLI, "put", self.db, "a", "--type", "text", "external"])
        self.assertEqual(self.call("get", id="a")["text"], "external")

    def test_inline_bundle(self):
        self.call("branch_create", name="dev")
        self.call("put", branch="dev", id="a", text="one")
        bundle = self.call("bundle_create", source="dev")["bundle"]
        self.assertEqual(self.call("bundle_inspect", bundle=bundle)["count"], 1)
        self.call("bundle_inspect", "ERR_INVALID_ARG", path="test")
        self.call("bundle_create", "ERR_INVALID_ARG", source="dev", output="escape")
        self.call("bundle_apply", "ERR_INVALID_ARG", bundle=bundle, path="escape")
        self.assertFalse((self.root / "escape").exists())
        self.call("bundle_apply", "ERR_CORRUPT", bundle="AA==", create_branch="never")
        self.assertNotIn("never", {b["name"] for b in self.call("branch_list")["branches"]})
        self.call("bundle_apply", bundle=bundle, create_branch="proposal")
        self.assertEqual(self.call("get", id="a", branch="proposal")["text"], "one")

    def test_change_cursor(self):
        self.call("put", id="a", text="one")
        self.call("delete", id="a")
        page = self.call("changes", limit=1)["rows"]
        self.assertTrue(page[-1]["more"])
        self.assertTrue(self.call("changes", since=page[-1]["cursor"])["rows"][0]["deleted"])

    def number_call(self, tool, args, token):
        # Construct the wire token directly: json.dumps(float("1e-400")) loses it.
        self.serial += 1
        request = {"jsonrpc": "2.0", "id": self.serial, "method": "tools/call",
                   "params": {"name": "blooddb_" + tool, "arguments": args}}
        return self.read(line(request).replace(b'"TOKEN"', token))

    def test_negative_zero_options_preserve_document_tokens(self):
        args = {"id": "a", "if_head": "TOKEN", "doc": {"n": "TOKEN"}}
        result = self.number_call("put", args, b"-0")["result"]
        self.assertFalse(result["isError"], result)
        self.assertEqual(result["structuredContent"]["rev"], 1)
        self.assertEqual(subprocess.check_output([CLI, "get", self.db, "a", "--raw"]), b'{"n":-0}')
        result = self.number_call("changes", {"since": "TOKEN"}, b"-0")["result"]
        self.assertFalse(result["isError"], result)
        self.assertEqual(result["structuredContent"]["rows"][0]["key"], "a")
        result = self.number_call("changes", {"limit": "TOKEN"}, b"-0")["result"]
        self.assertEqual(result["structuredContent"]["error"]["code"], "ERR_INVALID_ARG")

    def test_prefix_utf8_byte_limit(self):
        key = "é" * 128
        self.call("put", id=key, text="boundary")
        self.assertEqual(self.call("changes", prefix=key)["rows"][0]["key"], key)
        self.call("changes", "ERR_INVALID_ARG", prefix=key + "é")

    def test_invalid_numbers_never_reach_a_write(self):
        before = self.db.read_bytes()
        doc = {"nested": [{"n": "TOKEN"}]}
        calls = [
            ("put", {"id": "a", "doc": doc}),
            ("batch_atomic", {"edits": [{"op": "put", "id": "first", "text": "safe"},
                                        {"op": "put", "id": "a", "doc": doc}]}),
            ("edge_put", {"from": "a", "relation": "link", "to": "b", "doc": doc}),
            ("vector_put", {"id": "a", "vector": [1, "TOKEN"]}),
        ]
        for token in (b"1e-400", b"-0.01E-399", b"1e309", b"NaN", b"-Infinity",
                      b"9" * 129, b"9" * 4500, b"-" + b"1" * 128, b"1." + b"0" * 127):
            for tool, args in calls:
                with self.subTest(tool=tool, token=token[:12], size=len(token)):
                    reply = self.number_call(tool, args, token)
                    self.assertEqual((reply["id"], reply["error"]["code"]), (None, -32700))
        self.assertEqual(before, self.db.read_bytes())
        self.assertEqual(self.call("verify")["latest_rev"], 0)

    def test_number_boundaries_and_lossless_round_trip(self):
        # A transport integer can be wider than a signed document integer.
        ident = 10 ** 127
        self.assertEqual(self.read(line({"jsonrpc": "2.0", "id": ident, "method": "ping"}))["id"], ident)
        numbers = b"[-0,0e-400,5e-324,9223372036854775807,1.23456789012345678900,1." + b"0" * 126 + b"]"
        reply = self.number_call("put", {"id": "a", "doc": {"n": "TOKEN"}}, numbers)
        self.assertFalse(reply["result"]["isError"], reply)
        raw = subprocess.check_output([CLI, "get", self.db, "a", "--raw"])
        self.assertEqual(raw, b'{"n":' + numbers + b'}')
        result = self.rpc("tools/call", {"name": "blooddb_get", "arguments": {"id": "a"}})
        self.assertIn(numbers.decode(), result["content"][0]["text"])
        self.assertEqual(result["structuredContent"]["doc"]["n"], json.loads(numbers))
        result = self.rpc("tools/call", {"name": "blooddb_get_many",
                                         "arguments": {"keys": ["a"], "branches": ["main"]}})
        self.assertIn(numbers.decode(), result["content"][0]["text"])
        self.assertEqual(result["structuredContent"]["rows"][0]["doc"]["n"], json.loads(numbers))

    def test_get_many_reads_and_limits_across_live_branches(self):
        self.call("put", id="meta", text="first\nline")
        self.call("branch_create", name="run-b")
        self.call("branch_create", name="run-a")
        self.call("batch_atomic", branch="run-b", edits=[
            {"op": "delete", "id": "meta"}, {"op": "put", "id": "item/alpha", "base64": "AP8="}])
        before = self.db.read_bytes()
        keys = ["meta", "item/alpha"]
        rows = self.call("get_many", keys=keys, branches=["run-b", "run-a"])["rows"]
        self.assertEqual(rows, [
            dict(branch="run-b", commit=4, key="meta", found=False),
            dict(branch="run-b", commit=4, key="item/alpha", found=True, rev=3, kind="bytes", base64="AP8="),
            dict(branch="run-a", commit=1, key="meta", found=True, rev=1, kind="text", text="first\nline"),
            dict(branch="run-a", commit=1, key="item/alpha", found=False),
        ])
        self.assertEqual(self.call("get_many", keys=keys, branches_prefix="run-", limit=3),
                         {"rows": rows[2:] + rows[:1]})
        self.assertEqual(self.call("get_many", keys=keys, branches_prefix="none"), {"rows": []})
        self.call("get_many", keys=keys, branches=["main", "unknown"], limit=1, error="ERR_NOT_FOUND")
        self.assertEqual(self.db.read_bytes(), before)

    def test_batch_vector_accepts_exactly_one_encoding(self):
        vector = dict(op="vector", id="a")
        before = self.db.read_bytes()
        for bad in ({}, {"base64": "!"}, {"vector": [1], "base64": "AACAPw=="}):
            self.call("batch_atomic", edits=[dict(op="put", id="x", doc={}), {**vector, **bad}],
                      error="ERR_INVALID_ARG")
            self.assertEqual(self.db.read_bytes(), before)
        self.call("batch_atomic", edits=[dict(vector, base64="AACAPw==")])
        self.assertEqual(self.call("get", id="@vector/a")["base64"], "AACAPw==")
        self.assertEqual(self.call("context", vector_id="a")["seeds"][0]["score"], 1)

    def test_retrieval_gate(self):
        self.call("put", id="a", text="needle")
        self.call("branch_create", name="agent")
        self.call("delete", id="a", branch="agent")
        opts = dict(source="agent", eval_suite=[dict(id="q", text="needle", relevant=["a"])])
        self.assertEqual(self.call("review", **opts)["verdict"], "BLOCKED")
        plan = self.call("merge", dry_run=True, **opts)
        failure = self.call("merge", if_head=plan["ours"], if_source=plan["theirs"], error="ERR_INVARIANT", **opts)
        self.assertEqual(failure["retrieval"], plan["retrieval"])
        self.call("review", source="agent", eval_suite="file", error="ERR_INVALID_ARG")

    def test_merge_gates_and_closed_arguments(self):
        self.call("put", id="a", doc={"n": 1, "limit": 4})
        self.call("branch_create", name="agent")
        self.call("put", id="a", doc={"n": 1, "limit": 2}, branch="agent")
        self.call("put", id="a", doc={"n": 3, "limit": 4})
        self.call("edge_put", **{"from": "a", "relation": "tier", "to": "free", "branch": "agent"})
        self.call("vector_put", id="a", vector=[1, 0], branch="agent")
        self.call("vector_put", id="b", vector=[1, 0])
        before = self.db.read_bytes()
        opts = dict(source="agent", assertions=["n<@limit"], json_fields=True, unique_relations="tier",
                    disjoint_relations=["yes,no"], no_dangling_edges=True, atomic_prefixes="--dry-run")
        review = self.call("review", overlap_threshold=0.9, **opts)
        self.assertFalse(review["ready"])
        self.assertEqual(review["semantic_overlaps"][0]["ours_id"], "b")
        self.assertTrue(self.call("review", exclude=["a"], **opts)["ready"])
        plan = self.call("merge", dry_run=True, **opts)
        self.assertEqual(plan["ontology_violations"][0]["missing"], "to")
        failure = self.call("merge", if_head=plan["ours"], if_source=plan["theirs"], error="ERR_INVARIANT", **opts)
        self.assertEqual(failure["invariant_violations"], review["invariant_violations"])
        for bad in [dict(overlap_threshold=True), dict(overlap_threshold=0), dict(overlap_threshold=2),
                    dict(assertions=["n?"] * 17), dict(assertions="a\0?"), dict(assertions="é" * 2049),
                    dict(unique_relations=[False]), dict(disjoint_relations="a,a"), dict(no_dangling_edges="yes"),
                    dict(atomic_prefixes=[]), dict(only=["a"], exclude=["b"])]:
            self.call("review", source="agent", error="ERR_INVALID_ARG", **bad)
        # Raw JSON avoids Python float rounding so the wire token stays > 1.
        self.serial += 1
        raw_req = (
            f'{{"jsonrpc":"2.0","id":{self.serial},"method":"tools/call",'
            f'"params":{{"name":"blooddb_review","arguments":{{"source":"agent","overlap_threshold":1.00000000000000000001}}}}}}\n'
        ).encode()
        raw_reply = self.read(raw_req)
        self.assertTrue(raw_reply["result"]["isError"], raw_reply)
        self.assertEqual(raw_reply["result"]["structuredContent"]["error"]["code"], "ERR_INVALID_ARG", raw_reply)
        self.call("merge", source="agent", atomic_prefixes="--dry-run", error="ERR_INVALID_ARG")
        self.assertEqual(before, self.db.read_bytes())

    def test_branch_review_guarded_merge_and_rollback(self):
        first = {"state": "open", "owner": "Jo"}
        self.call("put", id="task", doc=first, if_head=0)
        snap = self.call("snapshot_create", name="base")
        self.call("branch_create", name="agent", snapshot="base")
        self.call("put", id="task", doc={**first, "owner": "Sam"}, branch="agent", if_head=snap["commit"])
        self.call("put", id="task", doc={**first, "state": "done"}, branch="main")
        self.assertEqual(self.call("get", id="task", commit=snap["commit"])["doc"], first)
        delta = self.call("diff", **{"from": "snapshot:base", "to": "agent", "values": True})
        self.assertEqual(delta["changes"][0]["after"]["doc"]["owner"], "Sam")
        self.assertEqual(self.call("diff", to="agent", prefix="other")["count"], 0)
        before = self.db.read_bytes()
        conflict = self.call("merge", source="agent", dry_run=True)
        self.assertEqual(conflict["conflicts"][0]["id"], "task")
        guards = {"if_head": conflict["ours"], "if_source": conflict["theirs"]}
        self.call("merge", source="agent", error="ERR_CONFLICT", **guards)
        preview = self.call("merge", source="agent", dry_run=True, json_fields=True)
        self.assertEqual(preview["conflicts"], [])
        for field in guards:
            self.call("merge", source="agent", json_fields=True, error="ERR_HEAD_CHANGED",
                      **{**guards, field: 0})
        self.assertEqual(before, self.db.read_bytes())
        merged = self.call("merge", source="agent", branch="main", json_fields=True, **guards)
        self.assertEqual(self.call("get", id="task")["doc"], {"owner": "Sam", "state": "done"})
        self.assertEqual(self.call("get", id="task", snapshot="base")["doc"], first)
        self.call("branch_delete", name="agent")
        self.call("branch_create", name="rogue", **{"from": "main"})
        self.call("delete", id="task", branch="rogue", if_head=merged["commit"])
        self.call("get", id="task", branch="rogue", error="ERR_NOT_FOUND")
        self.call("branch_delete", name="rogue")
        self.assertEqual([x["name"] for x in self.call("branch_list")["branches"]], ["main"])
        self.assertEqual(self.call("status")["commit"], merged["commit"])
        self.call("delete", id="task")
        prior = self.call("history", id="task")["revisions"]
        self.assertEqual(prior[-1]["op"], "delete")
        restored = self.call("restore", id="task", rev=prior[0]["rev"])
        self.assertGreater(restored["rev"], prior[-1]["rev"])
        self.assertEqual(self.call("get", id="task")["doc"], first)
        self.assertTrue(self.call("verify")["ok"])
        self.assertEqual(json.loads(subprocess.check_output([CLI, "get", self.db, "task"]))["doc"], first)

    def test_another_writer_moves_either_reviewed_head(self):
        self.call("put", id="doc", doc={"name": "first"})
        self.call("branch_create", name="agent")
        self.call("put", id="doc", doc={"name": "second"}, branch="agent")
        for target in ("main", "agent"):
            review = self.call("merge", source="agent", branch="main", dry_run=True)
            self.assertEqual(review["conflicts"], [])
            subprocess.check_output([CLI, "put", self.db, "concurrent-" + target, "{}", "--branch", target])
            before = self.db.read_bytes()
            self.call("merge", source="agent", branch="main", if_head=review["ours"],
                      if_source=review["theirs"], error="ERR_HEAD_CHANGED")
            self.assertEqual(self.db.read_bytes(), before)
            self.assertEqual(self.call("get", id="doc", branch="main")["doc"], {"name": "first"})
        self.assertTrue(self.call("verify")["ok"])

    def test_review_and_retrieval_tools(self):
        names = {"blooddb_" + key for key in ("review", "bisect", "search_diff", "eval")}
        tools = [t for t in self.rpc("tools/list")["tools"] if t["name"] in names]
        self.assertEqual(len(tools), 4)
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in tools))
        self.call("put", id="a", text="found")
        self.call("branch_create", name="agent")
        self.call("put", branch="agent", id="a", text="gone")
        before = self.db.read_bytes()
        views = ["branch:main", "branch:agent"]
        query = dict(id="q", text="found", relevant=["a"])
        review = self.call("review", source="agent", protect=["a"])
        self.assertEqual(review["verdict"], "BLOCKED")
        delta = self.call("search_diff", text="found", **{"from": views[0], "to": views[1]})
        self.assertEqual(delta["summary"]["exited"], 1)
        self.assertEqual(self.call("bisect", text="found", branch="agent", top=1, expect="a")["culprit_rev"], 2)
        self.assertTrue(self.call("eval", queries=[query], compare=views)["regressed"])
        for extra in ({"suite": "host.jsonl"}, {"k": True}, {"queries": [{**query, "vector": [False]}]},
                      {"queries": [{**query, "text": "a\0"}]}, {"queries": [{**query, "k": 1.5}]}):
            self.call("eval", error="ERR_INVALID_ARG", **{"queries": [query], "compare": views, **extra})
        self.call("bisect", text="found", top=1, expect="a", max_steps=1025, error="ERR_INVALID_ARG")
        self.call("merge", source="agent", only=["a"], exclude=["b"], dry_run=True, error="ERR_INVALID_ARG")
        self.assertEqual(self.call("merge", source="agent", exclude=["--preview"], dry_run=True)["changes"], 1)
        self.assertEqual(self.call("merge", source="agent", only=["--dry-run"], dry_run=True)["changes"], 0)
        self.assertEqual(self.db.read_bytes(), before)
        self.call("merge", source="agent", only=["a"], if_head=review["ours"], if_source=review["theirs"])
        self.assertEqual(self.call("get", id="a")["text"], "gone")

    def test_search_rejects_nul_before_dispatch(self):
        error = self.call("search", text="a\x00b", error="ERR_INVALID_ARG")
        self.assertEqual(error, {"code": "ERR_INVALID_ARG",
                                 "message": "arguments.text: invalid string or length"})
        # Text values travel on stdin and may still contain NUL.
        self.call("put", id="x", text="a\x00b")
        self.assertEqual(self.call("get", id="x")["text"], "a\x00b")
        self.assertEqual(self.call("search", text="a\nb")["hits"][0]["id"], "x")

    def test_field_blame_tool_preserves_view_and_document(self):
        tool, = [t for t in self.rpc("tools/list")["tools"] if t["name"] == "blooddb_blame"]
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        self.call("put", id="x", doc={"name": "a", "count": 1})
        self.call("branch_create", name="edit")
        self.call("put", id="x", branch="edit", doc={"name": "a", "count": 2})
        before = self.db.read_bytes()
        result = self.call("blame", id="x", branch="edit")
        self.assertEqual([(r["field"], r["commit"]) for r in result["fields"]], [("count", 3), ("name", 1)])
        self.assertEqual(self.call("blame", id="x", branch="edit", rev=1)["rev"], 1)
        self.call("blame", id="x", file="other.bdb", error="ERR_INVALID_ARG")
        self.assertEqual(before, self.db.read_bytes())

    def test_filtered_context_is_read_only_on_a_single_view(self):
        tool, = [t for t in self.rpc("tools/list")["tools"] if t["name"] == "blooddb_context"]
        self.assertEqual(tool["annotations"], dict(readOnlyHint=True, openWorldHint=False, destructiveHint=False))
        self.assertFalse(tool["inputSchema"]["additionalProperties"])
        self.assertEqual(tool["inputSchema"]["properties"]["max_nodes"]["maximum"], 1024)
        self.call("batch_atomic", edits=[
            dict(op="put", id="a", doc={"name": "hit", "n": 2, "tags": ["open"]}),
            dict(op="put", id="b", doc={"name": "next", "n": 3, "tags": ["open"]}),
            dict(op="vector", id="a", vector=[1, 0]),
            {"op": "edge", "from": "a", "relation": "link", "to": "b"},
            {"op": "edge", "from": "b", "relation": "link", "to": "a"},
        ])
        self.call("snapshot_create", name="base")
        self.call("put", id="a", doc={"name": "hit", "n": 0, "tags": ["open"]})
        before = self.db.read_bytes()
        where = ["n>=2", "tags~=open"]
        opts = dict(where=where, explain=True, snapshot="base")
        hits = self.call("search", text="hit", vector=[1, 0], **opts)["hits"]
        graph = self.call("context", text="hit", vector_id="a", hops=2, direction="both", relation="link",
                          max_nodes=2, max_edges=2, **opts)
        self.assertEqual(graph["seeds"], hits)
        self.assertEqual(graph["seeds"][0]["explain"]["bm25"]["terms"][0]["tf"], 1)
        self.assertEqual([x["id"] for x in graph["nodes"]], ["a", "b"])
        self.assertEqual(len(graph["edges"]), 2)
        self.assertFalse(graph["truncated"])
        self.assertEqual(self.call("context", vector=[1, 0], rev=4, where="n=2")["edges"], [])
        self.assertEqual(self.call("vector_search", query="a", **opts)["hits"][0]["explain"]["cosine"], 1)
        self.assertEqual(self.call("search", text="hit", where=where)["hits"], [])
        views = ["snapshot:base", "branch:main"]
        diff = self.call("search_diff", text="hit", where=where, **{"from": views[0], "to": views[1]})
        self.assertEqual(diff["summary"]["exited"], 1)
        self.assertEqual(self.call("bisect", text="hit", top=1, expect="a", where=where)["culprit_rev"], 6)
        suite = [dict(id="q", text="hit", relevant=["a"])]
        self.assertTrue(self.call("eval", queries=suite, compare=views, where=where)["regressed"])
        self.assertEqual(before, self.db.read_bytes())

    def test_context_schema_rejects_bad_inputs_and_unbounded_expansion(self):
        before = self.db.read_bytes()
        self.call("context", error="ERR_INVALID_ARG")
        for extra in ({"vector": [1], "vector_id": "x"}, {"hops": True}, {"hops": 9}, {"direction": "up"},
                      {"max_edges": 4097}, {"max_nodes": 0}, {"max_nodes": 1025}, {"where": []},
                      {"where": [1]}, {"where": ["x?"] * 17}, {"where": "x?\x00"},
                      {"where": "x=" + "é" * 2048}, {"where": "n==2"}, {"explain": "yes"},
                      {"file": "other.bdb"}, {"at": 1, "rev": 1}, {"rev": 1, "branch": "main"}):
            self.call("context", text="query", error="ERR_INVALID_ARG", **extra)
        self.assertEqual(before, self.db.read_bytes())

    def test_search_bm25_and_rrf(self):
        import math
        self.call("put", id="p/a", text="err_corrupt")
        self.call("vector_put", id="p/a", vector=[0, 1])
        self.call("vector_put", id="p/b", vector=[1, 0])
        self.call("snapshot_create", name="base")
        self.call("delete", id="p/a")
        self.assertEqual(self.call("search", text="err_corrupt")["hits"], [])
        for view in ({"at": 3}, {"snapshot": "base"}):
            hits = self.call("search", text="ERR_CORRUPT", vector=[1, 0], prefix="p/", **view)["hits"]
            self.assertEqual([x["id"] for x in hits], ["p/a", "p/b"])
            self.assertAlmostEqual(hits[0]["text_score"], math.log(4/3))
            self.assertEqual(hits[0]["vector_score"], 0)
            self.assertEqual(hits[0]["score"], (61 + 62) / (61 * 62))
            self.assertIsNone(hits[1]["text_rank"])

    def test_atomic_memory_and_error_rollback(self):
        edge = {"from": "a", "relation": "links", "to": "b"}
        edits = [{"op": "put", "id": "a", "text": "📎\nExample🌍"},
                 {"op": "vector", "id": "a", "vector": [1, 0]},
                 {"op": "edge", **edge, "doc": {"weight": 4}},
                 {"op": "put", "id": "b", "base64": "AP8="}]
        self.assertEqual(len(self.call("batch_atomic", edits=edits, if_head=0)["rows"]), 4)
        self.assertEqual(self.call("verify")["transactions"], 1)
        self.assertEqual(self.call("get", id="a")["text"], "📎\nExample🌍")
        self.assertEqual(self.call("get", id="b")["base64"], "AP8=")
        self.call("snapshot_create", name="base")
        self.call("branch_create", name="memory")
        self.call("vector_put", id="b", vector=[0, 1], branch="memory")
        self.call("edge_put", **edge, doc={"weight": 6}, branch="memory")
        self.assertEqual(self.call("vector_search", query=[0, 1], branch="memory",
                                   limit=1)["hits"][0]["id"], "b")
        self.assertEqual(self.call("vector_search", query="a", snapshot="base")["scanned"], 1)
        self.assertEqual(self.call("edge_list", id="b", incoming=True, branch="memory",
                                   relation="links")["edges"][0]["properties"]["weight"], 6)
        self.assertEqual(self.call("edge_list", id="a")["edges"][0]["properties"]["weight"], 4)
        self.assertEqual(self.call("edge_list", id="b")["edges"], [])
        before = self.db.read_bytes()
        bad = [{"op": "delete", "id": "a"}, {"op": "vector", "id": "b", "vector": [0, 0]}]
        err = self.call("batch_atomic", edits=bad, error="ERR_INVALID_VECTOR")
        self.assertEqual(err["line"], 2)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertTrue(self.call("verify")["ok"])

    def test_oversized_response_and_no_retry(self):
        self.call("put", id="large", text="x" * (2 * 1024**2))
        err = self.call("get", id="large", error="ERR_RESPONSE_TOO_LARGE")
        self.assertEqual(err["status"], 0)
        err = self.call("get_many", keys=["large"], branches_prefix="", error="ERR_RESPONSE_TOO_LARGE")
        self.assertEqual(err["status"], 0)
        self.assertEqual(self.call("verify")["latest_rev"], 1)
        self.call("put", id="--file", text="--stdin")
        self.assertEqual(self.call("get", id="--file")["text"], "--stdin")


@unittest.skipUnless(LIB.is_file(), "make bindings first")
class SessionCacheTests(unittest.TestCase):
    def test_native_engine_bounds_sessions_and_closes_them(self):
        sys.path.insert(0, str(ROOT / "mcp"))
        from blooddb_mcp import Engine
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        engine = Engine("native", CLI, LIB)
        self.addCleanup(engine.close)
        engine.MAX_SESSIONS = 2
        paths = [root / f"db{i}.bdb" for i in range(3)]
        for path in paths:
            engine.execute(path, ["init"], b"")
            engine.execute(path, ["put", "k", '{"n":1}'], b"")
        self.assertEqual(len(engine.sessions), 2)
        self.assertNotIn(str(paths[0]), engine.sessions)
        self.assertEqual(json.loads(engine.execute(paths[0], ["get", "k", "--raw"], b"")), {"n": 1})
        engine.close()
        self.assertEqual(engine.sessions, {})

    def test_uncertain_reply_drops_handle_without_replaying_a_write(self):
        from unittest.mock import patch
        sys.path.insert(0, str(ROOT / "mcp"))
        import blooddb_mcp as server

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "once.bdb"
            engine = server.Engine("native", CLI, LIB)
            self.addCleanup(engine.close)
            engine.execute(db, ["init"], b"")
            with patch.object(server, "MAX_OUTPUT", 1):
                with self.assertRaises(server.ResponseTooLarge) as err:
                    engine.execute(db, ["put", "k", "{}"], b"")
                self.assertEqual(err.exception.status, 0)
                self.assertNotIn(str(db), engine.sessions)
            self.assertEqual(json.loads(engine.execute(db, ["verify"], b""))["latest_rev"], 1)
            session = engine.sessions[str(db)]
            execute = session.execute

            def trap_after_write(*args, **kwargs):
                execute(*args, **kwargs)
                raise RuntimeError("simulated lost reply")

            with patch.object(session, "execute", side_effect=trap_after_write) as call:
                with self.assertRaisesRegex(RuntimeError, "lost reply"):
                    engine.execute(db, ["put", "k", '{"n":2}'], b"")
                call.assert_called_once()
            self.assertFalse(session.handle)
            self.assertNotIn(str(db), engine.sessions)
            self.assertEqual(json.loads(engine.execute(db, ["verify"], b""))["latest_rev"], 2)

    def test_pooled_session_refreshes_after_a_different_writer(self):
        sys.path.insert(0, str(ROOT / "mcp"))
        from blooddb_mcp import Engine, Database

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "shared.bdb"
            engine = Engine("native", CLI, LIB)
            self.addCleanup(engine.close)
            engine.execute(db, ["init"], b"")
            engine.execute(db, ["put", "k", '{"n":1}'], b"")
            self.assertEqual(json.loads(engine.execute(db, ["get", "k"], b""))["doc"], {"n": 1})
            session = engine.sessions[str(db)]
            Database(db, library=LIB).put("k", {"n": 2})
            self.assertEqual(json.loads(engine.execute(db, ["get", "k"], b""))["doc"], {"n": 2})
            self.assertIs(session, engine.sessions[str(db)])

    def test_failed_stdin_write_does_not_leak_into_the_next_command(self):
        sys.path.insert(0, str(ROOT / "mcp"))
        sys.path.insert(0, str(ROOT / "bindings/python"))
        from blooddb import BloodDBError
        from blooddb_mcp import Engine
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        db = root / "stdin.bdb"
        engine = Engine("native", CLI, LIB)
        self.addCleanup(engine.close)
        engine.execute(db, ["init"], b"")
        held = db.open("rb")
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX)
        with self.assertRaises(BloodDBError) as raised:
            engine.execute(db, ["put", "k", "--type", "text", "--stdin"], b"PREV")
        self.assertEqual(raised.exception.code, "ERR_IO")
        fcntl.flock(held, fcntl.LOCK_UN)
        engine.execute(db, ["put", "k", "--type", "text", "--stdin"], b"NEXT")
        reader = subprocess.check_output([CLI, "--durability", "buffered", "get", db, "k", "--raw"])
        self.assertEqual(reader, b"NEXT")


@unittest.skipUnless(LIB.is_file(), "make bindings first")
class NativeWorkflows(Workflows):
    def setUp(self):
        StdioCase.setUp(self)
        # Auto must take the ABI path even when there is no CLI to fall back to.
        self.start("--db", self.db, cli=self.root / "missing")
        self.call("init", memory=True)


if __name__ == "__main__":
    unittest.main()
