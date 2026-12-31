"""The release has no way to select another account home. These checks only read names of build files."""
from pathlib import Path
import os
import pwd
import subprocess
from tempfile import TemporaryDirectory
import unittest

from support import BUILD, RELEASE, command, daemon, environment

HOME = pwd.getpwuid(os.getuid()).pw_dir


def account(build, home):
    """Ask only for the path. Nothing in the folder is opened."""
    script = f"import('{build}/srt-host/account.mjs').then(m => console.log(m.accountHome()))"
    return subprocess.run([build / "srt-host/node", "-e", script], capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "HOME": home, "OD_ACCOUNT_HOME": home}, timeout=20)


class Release(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="od-release-", dir="/private/tmp")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_the_daemon_refuses_another_account_home(self):
        for program in (RELEASE, BUILD / "open-defense-daemon"):
            for value in (str(self.root), ""):
                with self.subTest(program=program, value=value):
                    env = dict(environment(self.root), OD_ACCOUNT_HOME=value)
                    process = subprocess.Popen([program], env=env, stderr=subprocess.PIPE)
                    try:
                        _, error = process.communicate(timeout=4)
                    except subprocess.TimeoutExpired:
                        process.terminate()
                        process.communicate()
                        self.fail("The daemon started")
                    self.assertEqual(process.returncode, 1)
                    self.assertIn(b"OD_ACCOUNT_HOME", error)
                    self.assertFalse((self.root / "state").exists())
        # Control: the same program starts without the variable. No session runs here.
        with daemon(self.root, program=RELEASE):
            self.assertEqual(command(self.root, "status")["status"], "online")

    def test_the_release_uses_only_the_home_from_the_system(self):
        result = account(RELEASE.parent, str(self.root))
        self.assertEqual((result.returncode, result.stdout.strip()), (0, HOME), result.stderr)

    def test_the_test_form_refuses_the_real_home(self):
        for home in (HOME, HOME + "/Library", str(Path(HOME).parent), ""):
            with self.subTest(home=home):
                self.assertNotEqual(account(BUILD, home).returncode, 0)
        result = account(BUILD, str(self.root))
        self.assertEqual((result.returncode, result.stdout.strip()), (0, str(self.root)), result.stderr)

    def test_the_two_forms_differ_in_one_file(self):
        for name in ("open-defense", "open-defense-daemon"):
            self.assertEqual((RELEASE.parent / name).read_bytes(), (BUILD / name).read_bytes(), name)
        result = subprocess.run(["/usr/bin/diff", "-rq", RELEASE.parent / "srt-host", BUILD / "srt-host"],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.stdout.splitlines(), [
            f"Files {RELEASE.parent}/srt-host/account.mjs and {BUILD}/srt-host/account.mjs differ"])


if __name__ == "__main__":
    unittest.main()
