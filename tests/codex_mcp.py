"""Optional Linux checks of merge previews through Codex, without a model turn."""
from __future__ import annotations

import json
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import FrameType

ROOT = Path(__file__).resolve().parents[1]
CONFIG = """\
model_provider = "offline"
model = "unused"
[model_providers.offline]
name = "No inference"
base_url = "http://127.0.0.1:1/v1"
wire_api = "responses"
requires_openai_auth = false
[analytics]
enabled = false
[mcp_servers.blooddb]
command = "python3"
args = ["/src/mcp/blooddb_mcp.py", "--db", "/data/task.bdb", "--backend", "native"]
"""


def timeout(signum: int, frame: FrameType | None) -> None:
    raise TimeoutError("Codex MCP check exceeded 60 seconds")


class CodexMCP(unittest.TestCase):
    def test_preview(self) -> None:
        self.run_codex(gated=False)

    def test_blocked_preview(self) -> None:
        self.run_codex(gated=True)

    def run_codex(self, *, gated: bool) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "data").mkdir(mode=0o700)
            (root / "config.toml").write_text(CONFIG, encoding="utf-8")
            # Give Codex only system tools, the server, its native library and fresh state.
            command = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session",
                       "--ro-bind", "/usr", "/usr", "--ro-bind", "/bin", "/bin",
                       "--ro-bind", "/lib", "/lib", "--ro-bind-try", "/lib64", "/lib64",
                       "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                       "--dir", "/home/test", "--dir", "/project", "--chdir", "/project",
                       "--bind", str(root / "data"), "/data", "--setenv", "HOME", "/home/test",
                       "--setenv", "CODEX_HOME", "/home/test/.codex",
                       "--ro-bind", str(root / "config.toml"), "/home/test/.codex/config.toml"]
            for path in ("mcp/blooddb_mcp.py", "mcp/blooddb_tools.py", "bindings/python/blooddb.py",
                         "build/libblooddb.so"):
                command.extend(["--ro-bind", str(ROOT / path), "/src/" + path])
            with subprocess.Popen([*command, "--", "codex", "app-server", "--stdio"],
                                  env={"PATH": "/usr/local/bin:/usr/bin:/bin"}, text=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                previous = signal.signal(signal.SIGALRM, timeout)
                signal.alarm(60)
                try:
                    self.exercise(proc, root / "data/task.bdb", gated=gated)
                    proc.communicate(timeout=10)
                    self.assertEqual(proc.returncode, 0)
                finally:
                    signal.alarm(0)
                    signal.signal(signal.SIGALRM, previous)
                    if proc.poll() is None:
                        proc.kill()

    def exercise(self, proc: subprocess.Popen[str], db: Path, *, gated: bool) -> None:
        serial = 0

        def send(**message: object) -> None:
            print(json.dumps(message), file=proc.stdin, flush=True)

        def rpc(method: str, **params: object) -> dict:
            nonlocal serial
            serial += 1
            send(id=serial, method=method, params=params)
            assert proc.stdout is not None
            for line in proc.stdout:
                reply = json.loads(line)
                if "method" in reply:
                    self.assertNotIn("id", reply, "Unexpected request from Codex")
                    continue  # Notifications can arrive between any two replies.
                self.assertEqual(reply["id"], serial)
                self.assertNotIn("error", reply, method)
                return reply["result"]
            self.fail(f"Codex closed stdout during {method}")

        rpc("initialize", clientInfo={"name": "blooddb_test", "version": "1"},
            capabilities={"experimentalApi": True})
        send(method="initialized")
        start = rpc("thread/start", cwd="/project", ephemeral=True, sandbox="read-only")
        thread = start["thread"]
        self.assertTrue(thread["ephemeral"])
        self.assertEqual(thread["turns"], [])
        self.assertEqual(start["sandbox"]["type"], "readOnly")
        self.assertFalse(start["sandbox"]["networkAccess"])
        deadline = time.monotonic() + 15
        while True:
            servers = rpc("mcpServerStatus/list", threadId=thread["id"], serverName="blooddb")["data"]
            if servers and servers[0]["tools"]:
                break
            if time.monotonic() >= deadline:
                self.fail(f"BloodDB tools not ready: {servers}")
            time.sleep(0.1)
        self.assertEqual(servers[0]["serverInfo"]["name"], "blooddb")

        previewed = False

        def call(tool: str, /, **args: object) -> dict:
            nonlocal previewed
            self.assertFalse(previewed, "No tools allowed after preview")
            if tool == "merge":
                self.assertIs(args.get("dry_run"), True)
                self.assertIs(args.get("json_fields"), True)
                previewed = True
            else:
                self.assertIn(tool, ("init", "status", "put", "snapshot_create", "branch_create",
                                     "branch_list", "get", "diff", "review"))
            name = "blooddb_" + tool
            self.assertIn(name, servers[0]["tools"])
            result = rpc("mcpServer/tool/call", threadId=thread["id"], server="blooddb",
                         tool=name, arguments=args)
            self.assertFalse(result.get("isError"), (name, result["content"]))
            value = json.loads(result["content"][0]["text"])
            if result.get("structuredContent") is not None:
                self.assertEqual(value, result["structuredContent"])
            return value

        call("init", memory=True)
        self.assertIs(call("status")["memory"], True)
        if gated:
            # Each stay is valid on its own, but the combined dates are reversed.
            key = "booking/101"
            rule = "booking/:arrival<@departure"
            call("put", id=key, doc={"arrival": 10, "departure": 20}, branch="main", if_head=0)
            base = call("snapshot_create", name="base")["commit"]
            call("branch_create", name="agent-1", snapshot="base")
            call("put", id=key, doc={"arrival": 18, "departure": 20}, branch="main", if_head=base)
            call("put", id=key, doc={"arrival": 10, "departure": 15}, branch="agent-1", if_head=base)

            before = db.read_bytes()
            review = call("review", source="agent-1", into="main", json_fields=True, assertions=[rule])
            self.assertIs(review["ready"], False)
            self.assertEqual(review["verdict"], "BLOCKED")
            expected = [{"id": key, "rule": rule, "reason": "predicate_failed"}]
            self.assertEqual(review["invariant_violations"], expected)
            self.assertEqual(db.read_bytes(), before, "Review modified the database")
            preview = call("merge", source="agent-1", branch="main", dry_run=True,
                           json_fields=True, assertions=[rule])
            self.assertIs(preview["dry_run"], True)
            self.assertEqual(preview["conflicts"], [])
            self.assertEqual(preview["invariant_violations"], expected)
            self.assertEqual(db.read_bytes(), before, "Preview modified the database")
            return

        original = {"status": "open", "owner": "Sam"}
        updated = {**original, "owner": "Alex"}
        call("put", branch="main", id="task", doc=original, if_head=0)
        base = call("snapshot_create", name="base")["commit"]
        call("branch_create", name="agent-1", snapshot="base")
        call("put", branch="agent-1", id="task", doc=updated, if_head=base)
        heads = {row["name"]: row["commit"] for row in call("branch_list")["branches"]}
        self.assertEqual(heads["main"], base)
        self.assertNotEqual(heads["agent-1"], base)
        self.assertEqual(call("get", id="task", snapshot="base")["doc"], original)
        self.assertEqual(call("get", id="task", branch="main")["doc"], original)
        self.assertEqual(call("get", id="task", branch="agent-1")["doc"], updated)
        diff = call("diff", **{"from": "main", "to": "agent-1"}, values=True)
        self.assertEqual((diff["from"], diff["to"], diff["count"]), (base, heads["agent-1"], 1))
        change, = diff["changes"]
        self.assertEqual((change["id"], change["change"]), ("task", "modified"))
        self.assertEqual(change["before"]["doc"], original)
        self.assertEqual(change["after"]["doc"], updated)

        before = db.read_bytes()
        preview = call("merge", source="agent-1", branch="main", dry_run=True, json_fields=True)
        self.assertIs(preview["dry_run"], True)
        self.assertEqual((preview["base"], preview["ours"], preview["theirs"]),
                         (base, heads["main"], heads["agent-1"]))
        self.assertEqual((preview["changes"], preview["conflicts"]), (1, []))
        self.assertEqual(db.read_bytes(), before, "Preview modified the database")
        print(f"Codex {thread['cliVersion']}: {heads}, {preview}")


if __name__ == "__main__":
    unittest.main()
