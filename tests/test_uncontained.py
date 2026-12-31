"""Test explicit uncontained runs with a local fixture only."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest

from support import CLI, environment


class Uncontained(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="od-plain-", dir="/private/tmp")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.state = self.root / "state"
        self.state.mkdir(mode=0o700)
        self.project = self.root / "project"
        self.project.mkdir()
        self.finish = self.project / "finish"
        self.finished = self.project / "finished"
        self.ready = self.project / "ready"
        agent = self.root / "fixture"
        agent.write_text("#!/bin/sh\ntrap 'exit 42' INT\ntrap 'echo done > finished' EXIT\n"
                         "echo $$ > ready\ntries=0\n"
                         "while [ ! -f finish ] && [ \"$tries\" -lt 300 ]; do\n"
                         "  /bin/sleep .02\n  tries=$((tries + 1))\ndone\nexit 37\n")
        agent.chmod(0o700)
        self.env = environment(self.root, agent)
        self.cli = CLI

    def start(self):
        client = subprocess.Popen([self.cli, "run", "codex", "--uncontained"], env=self.env,
                                  cwd=self.project, start_new_session=True,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop, client)
        return client

    def stop(self, client):
        self.finish.touch()
        if self.ready.is_file():
            self.wait_for(self.finished.is_file)
        if client.poll() is None:
            try:
                client.wait(timeout=3)
            except subprocess.TimeoutExpired:
                client.kill()
                client.wait(timeout=3)

    def wait_for(self, condition, seconds=4):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(.02)
        self.fail("Timed out waiting for fixture")

    @staticmethod
    def can_reserve(path):
        with path.open("rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            return True

    def server(self):
        server = socket.socket(socket.AF_UNIX)
        self.addCleanup(server.close)
        server.bind(str(self.state / "control.sock"))
        server.listen()
        server.settimeout(3)
        return server

    def receive_observe(self, server):
        peer, _ = server.accept()
        self.addCleanup(peer.close)
        peer.settimeout(4)
        reader = peer.makefile("rb")
        self.addCleanup(reader.close)
        command = json.loads(reader.readline(4096))
        self.assertEqual(command["op"], "observe")
        return peer, reader

    def test_killing_cli_keeps_both_update_locks_until_agent_exits(self):
        app = self.root / "Fixture.app/Contents/MacOS"
        app.mkdir(parents=True)
        self.cli = Path(shutil.copy(self.cli, app / "open-defense"))
        key = hashlib.sha256(os.fsencode(app)).hexdigest()[:32]
        locks = [self.state / "update.lock",
                 self.root / ".open-defense" / f"install-{key}" / "update.lock"]
        client = self.start()
        self.wait_for(lambda: self.ready.is_file() and self.ready.stat().st_size > 0)
        self.addCleanup(lambda: self.wait_for(lambda: all(self.can_reserve(p) for p in locks)))
        self.addCleanup(self.finish.touch)
        agent = int(self.ready.read_text())
        for lock in locks:
            self.assertFalse(self.can_reserve(lock), str(lock))
        client.kill()
        self.assertEqual(client.wait(timeout=3), -signal.SIGKILL)
        os.kill(agent, 0)
        self.assertFalse(self.finished.exists())
        self.assertEqual([self.can_reserve(lock) for lock in locks], [False, False])
        self.finish.touch()
        self.wait_for(lambda: all(self.can_reserve(p) for p in locks))

    def test_unresponsive_daemon_cannot_block_run(self):
        server = self.server()
        client = self.start()
        _, reader = self.receive_observe(server)
        self.finish.touch()
        self.assertEqual(client.wait(timeout=4), 37)
        self.assertTrue(self.ready.is_file())
        self.assertEqual(reader.readline(), b"")

    def test_observing_daemon_gets_exit_code(self):
        server = self.server()
        client = self.start()
        peer, reader = self.receive_observe(server)
        peer.sendall(b'{"v":1,"status":"observing"}\n')
        self.finish.touch()
        self.assertEqual(client.wait(timeout=4), 37)
        self.assertEqual(json.loads(reader.readline()), {"v": 1, "code": 37})

    def test_partial_reply_has_one_deadline(self):
        server = self.server()
        client = self.start()
        peer, reader = self.receive_observe(server)
        self.finish.touch()
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            try:
                peer.sendall(b" ")
            except (BrokenPipeError, ConnectionResetError):
                break
            if select.select([peer], [], [], .1)[0]:
                self.assertEqual(reader.readline(), b"")
                break
        else:
            self.fail("A partial reply kept the observation socket open")
        self.assertEqual(client.wait(timeout=3), 37)

    def test_terminal_interrupt_reaches_agent(self):
        client = self.start()
        self.wait_for(lambda: self.ready.is_file() and self.ready.stat().st_size > 0)
        os.killpg(client.pid, signal.SIGINT)
        self.assertEqual(client.wait(timeout=4), 42)

    def test_draining_daemon_refuses_run(self):
        server = self.server()
        client = self.start()
        peer, _ = self.receive_observe(server)
        peer.sendall(b'{"v":1,"status":"draining"}\n')
        self.assertEqual(client.wait(timeout=4), 125)
        self.assertFalse(self.ready.exists())


if __name__ == "__main__":
    unittest.main()
