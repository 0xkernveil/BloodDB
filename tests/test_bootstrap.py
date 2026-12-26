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
            "macos-arm64": "afa1d66753c45e036ff0764befcddab2395ea34f7819cd72b9e70ff7fcab03e3",
            "linux-x86_64": "94a976eface5c6d2aa6e47ecc67791e0efbd041c6cc01b56c430428855e3d654",
            "linux-arm64": "58787b4af1d1a2a8b778aaa78e596a35dfcaf8ba29c133a1e56e534521871297",
        }
        installer = (
            "https://raw.githubusercontent.com/anomalyco/blood/"
            "f3fc22cb0beab5bef698feaf274a7d472deb61af/tools/install/install.sh"
        )
        installer_sha = "efcfc001edd1fe2ca77705a0efbed7b780ce7efc7516ed6d64ec13699e1c6fc3"
        for target in ("macos-arm64", "linux-x86_64", "linux-arm64"):
            proc = self.invoke("--print", target)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            manifest = [line.split("  ") for line in proc.stdout.splitlines()]
            self.assertEqual(len(manifest), 4)
            for digest, _ in manifest:
                self.assertRegex(digest, "^[0-9a-f]{64}$")
            archive = f"blood-0.0.23-{target}.tar.gz"
            base = "https://github.com/anomalyco/blood/releases/download/v0.0.23/"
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
        entries = [f"{archives['blood-0.0.23-' + t + '.tar.gz']}  blood-0.0.23-{t}.tar.gz"
                   for t in ("linux-x86_64", "linux-arm64", "macos-arm64")]
        entries.extend([
            "5db3eb5c56217271f373b0000e5e6f8943a2eb22bf043af9d9da8aa95a2869dc  blood-0.0.23-windows-x86_64.zip",
            "391772344db1450bf999a4735881836f8ed751e51a93d6ce2dd546cbf76d62e7  UPGRADE.md",
            "98c74df46e5aa0b12d295c183f41989e539dd532b215a5150709593c21e9a1c6  api-diff.txt",
            "fff9702935f0de94a743c1864e821ab6473bfc526eb386a5b5731de8cc0bcc46  api-sigs.tar.gz",
        ])
        self.assertEqual(hashlib.sha256(("\n".join(entries) + "\n").encode()).hexdigest(), manifest[1][0])
        self.assertFalse((self.root / "build").exists())
        self.assertEqual(self.invoke("--print", "linux-unknown").returncode, 2)

    def test_unsupported_host_and_tampered_cache(self):
        self.stub("uname", 'echo "Other unsupported"')
        self.assertEqual(self.invoke().returncode, 1)
        self.assertFalse((self.root / "build").exists())
        build = self.root / "build/v0.0.23"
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
