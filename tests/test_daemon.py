from pathlib import Path
import plistlib
import sqlite3
import stat
import subprocess
from tempfile import TemporaryDirectory
import unittest

from support import DAEMON, RELEASE, command, connect, daemon, environment


class Daemon(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="od-test-", dir="/private/tmp")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.state = self.root / "state"

    def test_login_job_is_an_artifact_only(self):
        job = plistlib.loads((RELEASE.parent / "org.open-defense.daemon.plist").read_bytes())
        self.assertEqual(job["ProgramArguments"], [str(RELEASE)])
        self.assertTrue(job["RunAtLoad"])
        self.assertEqual(job["KeepAlive"], {"SuccessfulExit": False})
        self.assertEqual(job["Umask"], 0o077)

    def test_private_socket_and_single_writer(self):
        with daemon(self.root):
            self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((self.state / "control.sock").stat().st_mode), 0o600)
            second = subprocess.run([DAEMON], env=environment(self.root), capture_output=True, timeout=3)
            self.assertNotEqual(second.returncode, 0)
            self.assertEqual(command(self.root, "status")["status"], "online")
        self.assertFalse((self.state / "control.sock").exists())

    def test_unsafe_state_or_non_socket_is_refused(self):
        self.state.mkdir(mode=0o700)
        self.state.chmod(0o755)
        self.assertNotEqual(subprocess.run([DAEMON], env=environment(self.root),
                                          capture_output=True, timeout=3).returncode, 0)
        self.state.chmod(0o700)
        path = self.state / "control.sock"
        path.write_text("preserve")
        self.assertNotEqual(subprocess.run([DAEMON], env=environment(self.root),
                                          capture_output=True, timeout=3).returncode, 0)
        self.assertEqual(path.read_text(), "preserve")

    def test_same_user_can_only_propose_and_cannot_supply_a_role(self):
        with daemon(self.root) as server:
            self.assertEqual(command(self.root, "propose", "codex", "offline")["status"], "pending")
            self.assertEqual(command(self.root, "review")["status"], "denied")
            self.assertEqual(command(self.root, "confirm", "codex", "offline",
                                     ticket="fake-confirmation")["status"], "denied")
            self.assertEqual(command(self.root, "review", role="desktop")["status"], "denied")
            self.assertEqual(command(self.root, "propose", "claude", "all")["status"], "denied")
            server.kill()
            server.wait(4)
        with daemon(self.root):
            self.assertEqual(command(self.root, "confirm", "codex", "offline",
                                     ticket="fake-confirmation")["status"], "denied")
        with sqlite3.connect(self.state / "state.sqlite3") as db:
            self.assertEqual(db.execute("SELECT value FROM revision").fetchone(), (0,))
            self.assertEqual(db.execute("SELECT mode FROM policy WHERE agent=2").fetchone(), (1,))

    def test_no_arbitrary_text_is_logged_or_persisted(self):
        fake = "OD-FAKE-PAYLOAD-DO-NOT-PERSIST"
        with daemon(self.root) as server:
            with connect(self.root) as slow:
                slow.sendall(b'{"v":')
                self.assertEqual(command(self.root, "status")["status"], "online")
                self.assertEqual(command(self.root, "propose", "codex", fake)["status"], "denied")
                self.assertEqual(command(self.root, "status", body=fake)["status"], "denied")
            with connect(self.root) as oversized:
                oversized.sendall(b"a" * 4097)
                self.assertFalse(oversized.recv(1))
            self.assertEqual(command(self.root, "status")["status"], "online")
            server.terminate()
            logs = b"".join(server.communicate(timeout=4))
        self.assertNotIn(fake.encode(), logs)
        self.assertNotIn(b"OD-SYNTHETIC-DAEMON-MARKER", logs)
        for path in self.state.glob("state.sqlite3*"):
            self.assertNotIn(fake.encode(), path.read_bytes())
            self.assertNotIn(b"OD-SYNTHETIC-DAEMON-MARKER", path.read_bytes())
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
