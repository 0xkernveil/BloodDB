"""Network-free checks of the pinned host selection and fail-closed installer."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/bootstrap.sh"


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
        for target in ("macos-arm64", "linux-x86_64", "linux-arm64"):
            proc = self.invoke("--print", target)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            manifest = [line.split("  ") for line in proc.stdout.splitlines()]
            self.assertEqual(len(manifest), 4)
            for digest, _ in manifest:
                self.assertRegex(digest, "^[0-9a-f]{64}$")
            archive = f"blood-0.0.22-{target}.tar.gz"
            base = "https://github.com/anomalyco/blood/releases/download/v0.0.22/"
            self.assertEqual(manifest[1][1], base + "SHA256SUMS.txt")
            self.assertEqual(manifest[2][1], base + archive)
            self.assertEqual(manifest[3][1], "toolchain/bin/blood")
            archives[archive] = manifest[2][0]
        self.assertEqual(len(set(archives.values())), 3)
        # Reconstruct the released manifest, including Windows and non-compiler
        # assets, so changing one platform pin without the manifest fails.
        entries = [f"{archives['blood-0.0.22-' + t + '.tar.gz']}  blood-0.0.22-{t}.tar.gz"
                   for t in ("linux-x86_64", "linux-arm64", "macos-arm64")]
        entries.extend([
            "52292dd17861f8f33edab7b8f395e52487d184c5da01c6e2392d2cb2132cfbff  blood-0.0.22-windows-x86_64.zip",
            "83e4b8a61e6673b6649a290fbb36ae861f1f6b7dbe9eb1f4afe99a76ec76a297  UPGRADE.md",
            "fe3d71fa76ed24afae07375e3c810efaef471e7cedadb65087b8553ab794befa  api-diff.txt",
            "4e62207b79b48d6159a7f506777170daaed27cbcfedec7a90c9a2617de4baa6f  api-sigs.tar.gz",
        ])
        self.assertEqual(hashlib.sha256(("\n".join(entries) + "\n").encode()).hexdigest(), manifest[1][0])
        self.assertFalse((self.root / "build").exists())
        self.assertEqual(self.invoke("--print", "linux-unknown").returncode, 2)

    def test_unsupported_host_and_tampered_cache(self):
        self.stub("uname", 'echo "Other unsupported"')
        self.assertEqual(self.invoke().returncode, 1)
        self.assertFalse((self.root / "build").exists())
        build = self.root / "build/v0.0.22"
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
