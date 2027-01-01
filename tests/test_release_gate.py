"""Exercise the release script with local stand-ins. Never query a signing account."""
from pathlib import Path
import plistlib
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest


def script(path, body):
    path.write_text("#!/bin/bash\nset -eu\n" + body + "\n")
    path.chmod(0o700)


class ReleaseGate(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="od-sign-", dir="/private/tmp")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        scripts = self.root / "scripts"
        scripts.mkdir()
        shutil.copy("scripts/release", scripts)
        script(scripts / "bundle", ":")
        script(scripts / "sign-bundle", "echo signing >> trace; exit 69")
        script(scripts / "asc", "echo notarizing >> trace; exit 70")
        self.tools = self.root / ".build/sparkle/bin"
        self.tools.mkdir(parents=True)
        contents = self.root / ".build/Open Defense.app/Contents"
        (contents / "MacOS").mkdir(parents=True)
        script(contents / "MacOS/open-defense", "echo open-defense 1.0.1")
        (contents / "Info.plist").write_bytes(plistlib.dumps(dict(CFBundleVersion="1.0.1", SUPublicEDKey="fixture")))
        (self.root / "trace").touch()
        self.env = dict(PATH=f"{scripts}:/usr/bin:/bin", HOME=str(self.root), SUPublicEDKey="fixture")

    def attempt(self, lookup):
        script(self.tools / "generate_keys", """
[[ $# == 3 && $1 == -p && $2 == --account && $3 == "test account" ]]
echo lookup >> trace
""" + lookup)
        result = subprocess.run(["scripts/release", "--identity", "fixture", "--profile", "fixture",
                                 "--sparkle-account", "test account"], capture_output=True,
                                cwd=self.root, timeout=5, env=self.env)
        self.assertNotEqual(result.returncode, 0)
        return (self.root / "trace").read_text().splitlines()

    def test_mismatch_stops_before_signing_or_notarizing(self):
        self.assertEqual(self.attempt("echo different"), ["lookup"])

    def test_missing_account_stops_before_signing_or_notarizing(self):
        self.assertEqual(self.attempt("exit 1"), ["lookup"])

    def test_embedded_key_must_match_even_if_the_build_setting_matches(self):
        self.env["SUPublicEDKey"] = "different"
        self.assertEqual(self.attempt("echo different"), ["lookup"])

    def test_matching_public_key_reaches_the_signing_stub(self):
        self.assertEqual(self.attempt("echo fixture"), ["lookup", "signing"])
