"""Network-free checks of the test plan, pinned host selection and fail-closed installer."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/bootstrap.sh"


class BuildPlan(unittest.TestCase):
    def test_all_checks_catalog_and_standalone_mcp(self):
        plan = subprocess.check_output(["make", "-n", "test-all"], cwd=SCRIPT.parents[1],
                                       text=True, timeout=10)
        self.assertIn("scripts/mcp_catalog.py --check", plan)
        self.assertRegex(plan, r"BLOODDB_MCP_SERVER=binary .+ -m unittest tests/test_mcp\.py")


class Bootstrap(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        scripts = self.root / "scripts"
        scripts.mkdir()
        shutil.copy(SCRIPT, scripts)
        self.env = {**os.environ, "PATH": str(scripts) + os.pathsep + os.environ["PATH"]}
        # An attempted download can never use the network or silently pass.
        self.stub("curl", 'echo "Unexpected download" >&2; exit 97')

    def stub(self, name, body):
        path = self.root / "scripts" / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o700)

    def invoke(self, *args):
        return subprocess.run(["sh", "scripts/bootstrap.sh", *args], cwd=self.root, env=self.env,
                              capture_output=True, text=True, timeout=10)

    def test_release_plan(self):
        archives = {}
        binaries = {
            "macos-arm64": "b08e3888f5d24aa9f7974c3585361fc6866b51a3793bbb1fc89dbab342969eef",
            "linux-x86_64": "988ce52183d0709b86602a9cc49d8a83282b25a636c196c384806868568cba10",
            "linux-arm64": "352096ddb14ad462c8464e39ce1c2222098fda6a1f8b16ab679fafea10199853",
        }
        installer = (
            "https://raw.githubusercontent.com/anomalyco/blood/"
            "c3b7430d145ebedb7248e0b92a86780d14c8c211/tools/install/install.sh"
        )
        installer_sha = "29e42b571c5a519500dd65a94a285d20ade25f9a953f78c935f139309b526251"
        for target in ("macos-arm64", "linux-x86_64", "linux-arm64"):
            proc = self.invoke("--print", target)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            manifest = [line.split("  ") for line in proc.stdout.splitlines()]
            self.assertEqual(len(manifest), 4)
            for digest, _ in manifest:
                self.assertRegex(digest, "^[0-9a-f]{64}$")
            archive = f"blood-0.0.28-{target}.tar.gz"
            base = "https://github.com/anomalyco/blood/releases/download/v0.0.28/"
            self.assertEqual(manifest[0][0], installer_sha)
            self.assertEqual(manifest[0][1], installer)
            self.assertEqual(manifest[1][1], base + "SHA256SUMS.txt")
            self.assertEqual(manifest[2][1], base + archive)
            self.assertEqual(manifest[3][0], binaries[target])
            self.assertEqual(manifest[3][1], "toolchain/bin/blood")
            archives[archive] = manifest[2][0]
        self.assertEqual(len(set(archives.values())), 3)
        self.assertEqual(len(set(binaries.values())), 3)
        # Reconstruct the released manifest, including Windows and non-compiler
        # assets, so changing one platform pin without the manifest fails.
        entries = [f"{archives['blood-0.0.28-' + t + '.tar.gz']}  blood-0.0.28-{t}.tar.gz"
                   for t in ("linux-x86_64", "linux-arm64", "macos-arm64")]
        entries.extend([
            "096ab95093b94792736121437f43f5eed7a240d14030196c126db79dd1f6aa0b  blood-0.0.28-windows-x86_64.zip",
            "34c3cd5235948ec4c146a093ac40543cc0b104efbae07a57be6a61ce447ed544  UPGRADE.md",
            "83c93220651f27afe7ab42e2012e9b829a580230c8c4d9bac142797534abb964  api-diff.txt",
            "b6a2a760bc9904b9bd4be4f73f3260d7b47dcf38fd9e62f34aabcd608e3e6a7f  api-sigs.tar.gz",
        ])
        self.assertEqual(hashlib.sha256(("\n".join(entries) + "\n").encode()).hexdigest(), manifest[1][0])
        self.assertFalse((self.root / "build").exists())
        self.assertEqual(self.invoke("--print", "linux-unknown").returncode, 2)

    def test_unsupported_host_and_tampered_cache(self):
        self.stub("uname", 'echo "Other unsupported"')
        self.assertEqual(self.invoke().returncode, 1)
        self.assertFalse((self.root / "build").exists())
        build = self.root / "build/v0.0.28"
        build.mkdir(parents=True)
        installer = build / "install-blood.sh"
        installer.write_text("touch should-not-run\n")
        for host in ("Linux x86_64", "Linux aarch64", "Darwin arm64"):
            self.stub("uname", f'echo "{host}"')
            proc = self.invoke()
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn("Unexpected download", proc.stderr)
            self.assertNotIn("No pinned Blood compiler", proc.stderr)
            self.assertFalse((build / "should-not-run").exists())
        installer.unlink()
        installer.symlink_to(SCRIPT)
        self.assertIn("Refusing symlinked download", self.invoke().stderr)
