"""A synthetic account is permitted only in the separate test copy."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest


class BundleLayout(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="od-archive-", dir="/private/tmp")
        self.addCleanup(directory.cleanup)
        self.app = Path(directory.name) / "Fixture.app"
        self.module = self.app / "Contents/Resources/srt-host/account.mjs"
        self.module.parent.mkdir(parents=True)
        self.module.write_bytes(Path("source/srt-host/account.mjs").read_bytes())

    def check(self):
        return subprocess.run(["/bin/bash", "scripts/check-bundle-runtime", self.app],
                              capture_output=True, timeout=5)

    def test_release_module_only(self):
        self.assertEqual(self.check().returncode, 0)
        self.module.write_bytes(Path("tests/host/account.mjs").read_bytes())
        self.assertIn(b"release account", self.check().stderr)

    def test_reject_the_test_build_even_alongside_the_release(self):
        for name in ("Contents/.build/test", "Contents/Resources/test/srt-host"):
            with self.subTest(name=name):
                path = self.app / name
                path.mkdir(parents=True)
                (path / "account.mjs").write_bytes(Path("tests/host/account.mjs").read_bytes())
                self.assertIn(b"test build", self.check().stderr)
                (path / "account.mjs").unlink()
                path.rmdir()
                if path.parent.name == ".build":
                    path.parent.rmdir()
                self.assertEqual(self.check().returncode, 0)
