"""Exercise the app-owned daemon and update lock without starting a desktop."""
import ctypes
from pathlib import Path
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
                        LEASE.with_name("handoff.c"), LEASE.with_name("installer.c"),
                        "-framework", "CoreFoundation", "-framework", "ServiceManagement", "-o", lib], check=True, timeout=30)
        cls.lease = ctypes.CDLL(str(lib))
        cls.lease.od_configure.restype = ctypes.c_bool
        cls.lease.od_configure.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        cls.lease.od_reserve_update.restype = ctypes.c_int32
        cls.lease.od_reserve_update.argtypes = []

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
        self.state.mkdir(mode=0o700)
        self.assertTrue(self.configure())

    def configure(self):
        root = bytes(self.state)
        return self.lease.od_configure(root, len(root))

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
        self.assertEqual(self.lease.od_reserve_update(), 0)
        self.assertIsNone(client.poll())
        client.communicate(input=b"finish\n", timeout=5)
        self.assertEqual(client.returncode, 0)
        self.assertEqual((self.project / "done").read_text(), "finished\n")
        self.assertEqual(server.wait(5), 0)
        self.assertEqual(self.lease.od_reserve_update(), 1)
        blocked = subprocess.run([DAEMON], env=self.env, capture_output=True, timeout=3)
        self.assertNotEqual(blocked.returncode, 0)
        self.lease.od_cancel_update()
        with daemon(self.root):
            self.assertEqual(command(self.root, "status")["status"], "online")

    def test_external_daemon_is_never_stopped(self):
        with daemon(self.root) as external:
            attempt = subprocess.run([DAEMON, "--managed"], env=self.env, input=b"", capture_output=True, timeout=3)
            self.assertNotEqual(attempt.returncode, 0)
            self.assertEqual(self.lease.od_reserve_update(), 0)
            self.assertIsNone(external.poll())
            self.assertEqual(command(self.root, "status")["status"], "online")

    def test_lease_also_covers_an_independent_uncontained_run(self):
        client = self.client("--uncontained")
        self.assertEqual(self.lease.od_reserve_update(), 0)
        client.communicate(input=b"finish\n", timeout=5)
        self.assertEqual(client.returncode, 0)
        self.assertEqual(self.lease.od_reserve_update(), 1)
        attempt = subprocess.run([CLI, "run", "codex", "--uncontained"], env=self.env, cwd=self.project,
                                 input=b"", capture_output=True, timeout=3)
        self.assertEqual(attempt.returncode, 125)

    def test_a_file_left_by_an_old_updater_never_blocks_a_restart(self):
        marker = self.state / "update.lock"
        marker.touch(mode=0o600)  # Match the old updater's private file mode.
        for previous in (b"1.0.1", b"partial", b"1" * 8192):
            with self.subTest(length=len(previous)):
                marker.write_bytes(previous)
                self.assertTrue(self.configure())
                with daemon(self.root):
                    self.assertEqual(command(self.root, "status")["status"], "online")
                self.assertEqual(self.lease.od_reserve_update(), 1)
                self.lease.od_cancel_update()

    def test_a_reservation_writes_no_target_version(self):
        self.assertEqual(self.lease.od_reserve_update(), 1)
        self.assertEqual((self.state / "update.lock").read_bytes(), b"")

    def test_world_readable_lock_files_are_still_refused(self):
        marker = self.state / "update.lock"
        marker.write_bytes(b"1.0.1")
        marker.chmod(0o644)
        self.assertEqual(self.lease.od_reserve_update(), -1)
        attempt = subprocess.run([DAEMON], env=self.env, capture_output=True, timeout=3)
        self.assertNotEqual(attempt.returncode, 0)

    def test_gate_does_not_follow_links(self):
        victim = self.root / "fixture"
        victim.write_bytes(b"keep")
        (self.state / "update.lock").symlink_to(victim)
        self.assertEqual(self.lease.od_reserve_update(), -1)
        self.assertTrue(self.configure())
        attempt = subprocess.run([DAEMON], env=self.env, capture_output=True, timeout=3)
        self.assertNotEqual(attempt.returncode, 0)
        self.assertEqual(victim.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
