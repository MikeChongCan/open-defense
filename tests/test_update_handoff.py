"""Crash the controller at each admission boundary. No Apple services or windows."""
import fcntl
import hashlib
import os
import plistlib
from pathlib import Path
import select
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest

from support import CLI, DAEMON, command, daemon, environment

UPDATES = Path(__file__).resolve().parents[1] / "source/packages/updates"
TESTS = Path(__file__).resolve().parent


class Handoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory(prefix="od-guard-", dir="/private/tmp")
        cls.addClassCleanup(temp.cleanup)
        cls.binary = Path(temp.name) / "Open Defense"
        cls.guard = Path(temp.name) / "open-defense-update-guard"
        cls.adapter = Path(temp.name) / "OpenDefenseUpdates.dylib"
        flags = ["/usr/bin/clang", "-Wall", "-Wextra", "-Werror"]
        subprocess.run([*flags, UPDATES / "lease.c", UPDATES / "loader.c", UPDATES / "handoff.c",
                        TESTS / "installer-job.c", TESTS / "update-gate.c", "-o", cls.binary],
                       check=True, timeout=30)
        subprocess.run([*flags, UPDATES / "guard.c", TESTS / "installer-job.c", "-o", cls.guard],
                       check=True, timeout=30)
        subprocess.run([*flags, "-dynamiclib", TESTS / "update-adapter.c", "-o", cls.adapter],
                       check=True, timeout=30)

    def setUp(self):
        temp = TemporaryDirectory(prefix="od-bridge-", dir="/private/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "Fixture.app/Contents/MacOS"
        self.folder.mkdir(parents=True)
        self.app = Path(shutil.copy(self.binary, self.folder))
        self.guard_path = Path(shutil.copy(self.guard, self.folder))
        frameworks = self.folder.parent / "Frameworks"
        frameworks.mkdir()
        shutil.copy(self.adapter, frameworks)
        self.version("1.0.0")
        self.server = Path(shutil.copy(DAEMON, self.folder))
        self.cli = Path(shutil.copy(CLI, self.folder))
        self.agent = self.root / "agent"
        self.agent.write_text("#!/bin/sh\necho started > ready\n")
        self.agent.chmod(0o700)
        self.project = self.root / "project"
        self.project.mkdir()
        self.env = environment(self.root, self.agent)
        key = hashlib.sha256(os.fsencode(self.folder)).hexdigest()[:32]
        self.locks = [self.root / "state/update.lock",
                      self.root / ".open-defense" / f"install-{key}" / "update.lock"]

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.kill()
        proc.communicate(timeout=5)

    def version(self, version):
        info = self.folder.parent / "Info.plist"
        info.write_bytes(plistlib.dumps(dict(CFBundleVersion=version, CFBundleExecutable="Open Defense")))

    def start(self, phase):
        app = subprocess.Popen([self.app, phase], cwd=self.root, env=self.env,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(self.stop, app)
        self.assertTrue(select.select([app.stdout], [], [], 4)[0])
        self.assertEqual(app.stdout.readline(), b"ready\n")
        return app

    def restart(self):
        for version in ("1.0.0", "1.0.1", "1.0.2"):
            with self.subTest(version=version):
                self.version(version)
                self.assertEqual(subprocess.run([self.app], cwd=self.root, env=self.env,
                                                timeout=3).returncode, 0)

    def locked(self, path):
        if not path.exists():
            return False
        with path.open("rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                return False
            except BlockingIOError:
                return True

    def recovered(self):
        deadline = time.monotonic() + 4
        while any(map(self.locked, self.locks)) and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertEqual(list(map(self.locked, self.locks)), [False, False])
        self.restart()
        self.assertEqual(subprocess.run([self.app, "busy"], cwd=self.root, env=self.env, timeout=3).returncode, 0)
        with daemon(self.root, self.agent, self.server):
            self.assertEqual(command(self.root, "status")["status"], "online")
        result = subprocess.run([self.cli, "run", "codex", "--uncontained"], env=self.env,
                                cwd=self.project, capture_output=True, timeout=4)
        self.assertEqual(result.returncode, 0)
        self.assertTrue((self.project / "ready").exists())

    def installer(self):
        process = subprocess.Popen(["/bin/cat"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                   cwd=self.root, env=self.env)
        self.addCleanup(self.stop, process)
        (self.root / "installer").write_text(str(process.pid))
        return process

    def denied(self):
        self.restart()  # Updater initialization is independent of admission.
        self.assertEqual(subprocess.run([self.app, "busy"], cwd=self.root, env=self.env, timeout=3).returncode, 4)
        self.assertEqual(list(map(self.locked, self.locks)), [True, True])
        for state in ("state", "other"):
            env = dict(self.env, OD_STATE=str(self.root / state))
            self.assertNotEqual(subprocess.run([self.server], env=env, capture_output=True,
                                               timeout=3).returncode, 0)
            for mode in ([], ["--uncontained"]):
                attempt = subprocess.run([self.cli, "run", "codex", *mode], cwd=self.project, env=env,
                                         input=b"", capture_output=True, timeout=5)
                self.assertEqual(attempt.returncode, 125)
        self.assertFalse((self.project / "ready").exists())

    def test_crash_before_download(self):
        app = self.start("check")
        self.assertFalse(any(map(self.locked, self.locks)))
        self.stop(app)
        self.recovered()

    def test_crash_during_download(self):
        # The simulated download is unfinished. Admission is still open.
        app = self.start("download")
        self.assertFalse(any(map(self.locked, self.locks)))
        with daemon(self.root, self.agent, self.server):
            self.stop(app)
            self.assertEqual(command(self.root, "status")["status"], "online")
        self.recovered()

    def test_crash_after_staging_without_a_live_installer(self):
        app = self.start("staged")
        self.assertTrue(all(map(self.locked, self.locks)))
        self.stop(app)
        self.recovered()

    def test_crash_during_install_and_relaunch(self):
        app = self.start("staged")
        installer = self.installer()
        self.stop(app)
        self.denied()
        installer.communicate(timeout=3)
        self.recovered()

    def test_failed_install_after_normal_app_exit(self):
        app = self.start("staged")
        installer = self.installer()
        app.communicate(timeout=4)
        self.denied()
        self.stop(installer)
        self.recovered()

    def test_abort_after_staging_waits_for_the_installer_to_stop(self):
        app = self.start("staged")
        installer = self.installer()
        app.communicate(input=b"x", timeout=3)
        self.denied()
        self.stop(installer)
        self.recovered()

    def test_no_install_if_guard_cannot_start(self):
        self.guard_path.unlink()
        result = subprocess.run([self.app, "staged"], cwd=self.root, env=self.env, input=b"", timeout=3)
        self.assertEqual(result.returncode, 3)
        self.recovered()

    def test_daemon_in_another_state_blocks_staging_for_this_app(self):
        with daemon(self.root, self.agent, self.server):
            other = dict(self.env, OD_STATE=str(self.root / "other"))
            result = subprocess.run([self.app, "staged"], cwd=self.root, env=other, input=b"", timeout=3)
            self.assertEqual(result.returncode, 3)
            self.assertEqual(command(self.root, "status")["status"], "online")
        self.recovered()

    def test_registered_exit_survives_the_job_disappearing_from_lookup(self):
        app = self.start("staged")
        installer = self.installer()
        deadline = time.monotonic() + 4
        while not (self.root / "watching").exists() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue((self.root / "watching").exists())
        (self.root / "installer").unlink()
        self.stop(app)
        self.denied()
        self.stop(installer)
        self.recovered()

    def test_live_job_rejects_admission_even_when_both_guard_and_controller_die(self):
        (self.root / "crash-guard").touch()
        app = self.start("staged")
        installer = self.installer()
        self.stop(app)
        deadline = time.monotonic() + 4
        while any(map(self.locked, self.locks)) and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertEqual(list(map(self.locked, self.locks)), [False, False])
        self.restart()
        for action, refusal in [("busy", 4), ("admit", 5), ("staged", 3)]:
            attempt = subprocess.run([self.app, action], cwd=self.root, env=self.env, input=b"", timeout=3)
            self.assertEqual(attempt.returncode, refusal)
        self.stop(installer)
        self.assertEqual(subprocess.run([self.app, "admit"], cwd=self.root, env=self.env, timeout=3).returncode, 0)
        self.recovered()
