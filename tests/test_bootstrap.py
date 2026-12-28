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
        binaries = {
            "macos-arm64": "50913458f1b8177e8a094bb49efec55f5c7d13c6fedd06feef828207a2eba1c6",
            "linux-x86_64": "1b4f8035447afe307ce1c48239579948ddab8b0014e09f44661e7eafd63192de",
            "linux-arm64": "aaa7315603a5396171a94babf95bfb3b499df3a542764e7154ce1366ef841580",
        }
        installer = (
            "https://raw.githubusercontent.com/anomalyco/blood/"
            "427981f4d5a53da52eaa1f70b75170bd23c2de46/tools/install/install.sh"
        )
        installer_sha = "274a4dcb8b763c0f565110f77aa764f26b1d46dd071cbed569ecf195ede8adb3"
        for target in ("macos-arm64", "linux-x86_64", "linux-arm64"):
            proc = self.invoke("--print", target)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            manifest = [line.split("  ") for line in proc.stdout.splitlines()]
            self.assertEqual(len(manifest), 4)
            for digest, _ in manifest:
                self.assertRegex(digest, "^[0-9a-f]{64}$")
            archive = f"blood-0.0.25-{target}.tar.gz"
            base = "https://github.com/anomalyco/blood/releases/download/v0.0.25/"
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
        entries = [f"{archives['blood-0.0.25-' + t + '.tar.gz']}  blood-0.0.25-{t}.tar.gz"
                   for t in ("linux-x86_64", "linux-arm64", "macos-arm64")]
        entries.extend([
            "5a1b0c39c73243f5371d05e60f9f9880255f1d8e3b5069a86c4c77f4bf81b914  blood-0.0.25-windows-x86_64.zip",
            "e27a21eb6a7d4a70166361d9e279723ab1d937bdebb50fae3d56ec487ebba78c  UPGRADE.md",
            "473cb3baf2f74785f944a80adedfd0ad52503e3d3a95dcf73db1f6bf545d41ae  api-diff.txt",
            "883caa2f849d8f7f03694a097e93ef65e1ef83fe80e18307e02a44de76405721  api-sigs.tar.gz",
        ])
        self.assertEqual(hashlib.sha256(("\n".join(entries) + "\n").encode()).hexdigest(), manifest[1][0])
        self.assertFalse((self.root / "build").exists())
        self.assertEqual(self.invoke("--print", "linux-unknown").returncode, 2)

    def test_unsupported_host_and_tampered_cache(self):
        self.stub("uname", 'echo "Other unsupported"')
        self.assertEqual(self.invoke().returncode, 1)
        self.assertFalse((self.root / "build").exists())
        build = self.root / "build/v0.0.25"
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
