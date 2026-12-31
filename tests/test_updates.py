"""Exercise the app-owned daemon and update lock without starting a desktop."""
import ctypes
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest

from support import CLI, DAEMON, command, daemon, environment

LEASE = Path(__file__).resolve().parents[1] / "source/packages/updates/lease.c"


class Updates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory(prefix="od-lock-", dir="/private/tmp")
        cls.addClassCleanup(directory.cleanup)
        lib = Path(directory.name) / "lease.dylib"
        subprocess.run(["/usr/bin/clang", "-Wall", "-Wextra", "-Werror", "-dynamiclib", LEASE,
                        "-o", lib], check=True, timeout=30)
        cls.lease = ctypes.CDLL(str(lib))
        cls.lease.od_installed.restype = ctypes.c_bool
        cls.lease.od_installed.argtypes = [ctypes.c_char_p, ctypes.c_size_t] * 2
        cls.lease.od_reserve_update.restype = ctypes.c_bool
        cls.lease.od_reserve_update.argtypes = [ctypes.c_char_p]

    def setUp(self):
        folder = TemporaryDirectory(prefix="od-lifecycle-", dir="/private/tmp")
        self.addCleanup(folder.cleanup)
        self.addCleanup(self.lease.od_cancel_update)
        self.root = Path(folder.name)
        self.agent = self.root / "agent"
        self.agent.write_text("#!/bin/sh\necho ok > ready\nread input\necho finished > done\n")
        self.agent.chmod(0o700)
        self.project = self.root / "project"
        self.project.mkdir()
        self.env = environment(self.root, self.agent)
        self.state = self.root / "state"
        self.assertTrue(self.installed(b"1.0.0"))

    def installed(self, version):
        root = bytes(self.state)
        return self.lease.od_installed(root, len(root), version, len(version))

    def managed(self):
        server = subprocess.Popen([DAEMON, "--managed"], env=self.env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop, server)
        for _ in range(160):
            if server.poll() is not None:
                self.fail("managed daemon did not start")
            try:
                if command(self.root, "status")["status"] == "online":
                    return server
            except (FileNotFoundError, ConnectionRefusedError):
                pass
            time.sleep(.025)
        self.fail("daemon startup timed out")

    def stop(self, proc):
        if proc.poll() is None:
            proc.kill()
        proc.communicate(timeout=5)

    def client(self, *args):
        client = subprocess.Popen([CLI, "run", "codex", *args], env=self.env, cwd=self.project,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop, client)
        for _ in range(400):
            if (self.project / "ready").exists():
                return client
            if client.poll() is not None:
                self.fail("fixture did not start")
            time.sleep(.025)
        self.fail("session startup timed out")

    def test_wait_for_exit_and_exclude_replacement_races(self):
        server = self.managed()
        client = self.client()
        server.stdin.close()
        server.stdin = None
        self.assertEqual(command(self.root, "run", "claude", project=str(self.project))["status"], "draining")
        self.assertFalse(self.lease.od_reserve_update(b"1.0.1"))
        self.assertIsNone(client.poll())
        client.communicate(input=b"finish\n", timeout=5)
        self.assertEqual(client.returncode, 0)
        self.assertEqual((self.project / "done").read_text(), "finished\n")
        self.assertEqual(server.wait(5), 0)
        self.assertTrue(self.lease.od_reserve_update(b"1.0.1"))
        blocked = subprocess.run([DAEMON], env=self.env, capture_output=True, timeout=3)
        self.assertNotEqual(blocked.returncode, 0)
        self.lease.od_cancel_update()
        with daemon(self.root):
            self.assertEqual(command(self.root, "status")["status"], "online")

    def test_external_daemon_is_never_stopped(self):
        with daemon(self.root) as external:
            attempt = subprocess.run([DAEMON, "--managed"], env=self.env, input=b"", capture_output=True, timeout=3)
            self.assertNotEqual(attempt.returncode, 0)
            self.assertFalse(self.lease.od_reserve_update(b"1.1"))
            self.assertIsNone(external.poll())
            self.assertEqual(command(self.root, "status")["status"], "online")

    def test_lease_also_covers_an_independent_uncontained_run(self):
        client = self.client("--uncontained")
        self.assertFalse(self.lease.od_reserve_update(b"1.0.1"))
        client.communicate(input=b"finish\n", timeout=5)
        self.assertEqual(client.returncode, 0)
        self.assertTrue(self.lease.od_reserve_update(b"1.0.1"))
        attempt = subprocess.run([CLI, "run", "codex", "--uncontained"], env=self.env, cwd=self.project,
                                 input=b"", capture_output=True, timeout=3)
        self.assertEqual(attempt.returncode, 125)

    def test_only_the_target_can_reopen_after_the_old_app_exits(self):
        marker = self.state / "update.lock"
        marker.write_bytes(b"1.0.1")
        self.assertFalse(self.installed(b"1.0.0"))
        self.assertNotEqual(subprocess.run([DAEMON], env=self.env, capture_output=True, timeout=3).returncode, 0)
        self.assertTrue(self.installed(b"1.0.1"))
        self.assertEqual(marker.read_bytes(), b"")
        with daemon(self.root):
            self.assertEqual(command(self.root, "status")["status"], "online")

    def test_one_installation_with_two_state_directories(self):
        folder = self.root / "Fixture.app/Contents/MacOS"
        folder.mkdir(parents=True)
        desktop = folder / "Open Defense"
        server = folder / "open-defense-daemon"
        cli = folder / "open-defense"
        shutil.copy(DAEMON, server)
        shutil.copy(CLI, cli)
        subprocess.run(["/usr/bin/clang", "-Wall", "-Wextra", "-Werror", LEASE,
                        Path(__file__).with_name("update-gate.c"), "-o", desktop], check=True, timeout=30)
        other_state = dict(self.env, OD_STATE=str(self.root / "other"))

        def app(*versions):
            return subprocess.run([desktop, *versions], env=other_state, timeout=5).returncode

        with daemon(self.root, self.agent, server):
            self.assertEqual(app("1.0.0", "1.0.1"), 3)
            self.assertEqual(command(self.root, "status")["status"], "online")
        self.assertEqual(app("1.0.0", "1.0.1"), 0)
        self.assertEqual(app("1.0.0"), 2)
        self.assertNotEqual(subprocess.run([server], env=self.env, capture_output=True, timeout=3).returncode, 0)
        attempt = subprocess.run([cli, "run", "codex", "--uncontained"], env=self.env, cwd=self.project,
                                 input=b"finish\n", capture_output=True, timeout=5)
        self.assertEqual(attempt.returncode, 125)
        self.assertFalse((self.project / "ready").exists())
        self.assertEqual(app("1.0.1"), 0)
        with daemon(self.root, self.agent, server):
            self.assertEqual(command(self.root, "status")["status"], "online")

    def test_gate_does_not_follow_links(self):
        victim = self.root / "fixture"
        victim.write_bytes(b"keep")
        (self.state / "update.lock").unlink()
        (self.state / "update.lock").symlink_to(victim)
        self.assertFalse(self.lease.od_reserve_update(b"1.2"))
        self.assertFalse(self.installed(b"1.0.0"))
        self.assertEqual(victim.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
