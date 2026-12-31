"""Drive an interactive contained session from a terminal that the test owns."""
import fcntl
import os
from pathlib import Path
import pty
import re
import select
import signal
import struct
import subprocess
from tempfile import TemporaryDirectory
import termios
import time
import unittest

from support import CLI, command, daemon, environment

FIXTURE = Path(__file__).parent / "escape/terminal.c"


class Terminal(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="od-tty-", dir="/private/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.agent = self.root / "agent"
        self.output = b""

    def terminal(self):
        pair = pty.openpty()
        for fd in pair:
            self.addCleanup(os.close, fd)
        return pair

    def program(self, script):
        self.agent.write_text("#!/bin/sh\n" + script + "\n")
        self.agent.chmod(0o700)

    def start(self, slave):
        client = subprocess.Popen([CLI, "run", "claude"], cwd=self.project, env=environment(self.root, self.agent),
                                  stdin=slave, stdout=slave, stderr=subprocess.PIPE, start_new_session=True)
        def stop():
            if client.poll() is None:
                client.kill()
            client.communicate(timeout=5)
        self.addCleanup(stop)
        return client

    def expect(self, master, text, count=1):
        end = time.monotonic() + 10
        while self.output.count(text) < count:
            self.assertGreater(end, time.monotonic(), (text, self.output))
            if select.select([master], [], [], 0.2)[0]:
                self.output += os.read(master, 8192)
            self.assertNotIn(b"check failed", self.output)

    def test_control_of_only_the_private_terminal(self):
        subprocess.run(["/usr/bin/clang", "-Wall", "-Wextra", "-Werror", str(FIXTURE), "-o", str(self.agent)],
                       check=True, timeout=30)
        master, slave = self.terminal()
        _, other = self.terminal()
        settings = termios.tcgetattr(other)
        (self.project / "terminals").write_text(os.ttyname(other))
        with daemon(self.root, self.agent):
            client = self.start(slave)
            for turn in (1, 2):
                self.expect(master, b"raw\r\n", turn)
                os.write(master, b"\x03")
            self.expect(master, b"interrupt")
            os.write(master, b"\x03")
            self.expect(master, b"resize")
            fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 41, 97, 0, 0))
            client.send_signal(signal.SIGWINCH)
            self.expect(master, b"terminal checks passed")
            self.assertEqual(client.wait(10), 9)
        self.assertEqual(termios.tcgetattr(other), settings)

    def test_standard_tools_can_control_the_terminal(self):
        self.program("stty raw -echo && stty sane && stty size </dev/tty && echo via-tty >/dev/tty")
        master, slave = self.terminal()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 33, 111, 0, 0))
        with daemon(self.root, self.agent):
            client = self.start(slave)
            self.expect(master, b"via-tty")
            self.assertEqual(client.wait(10), 0)
        self.assertRegex(self.output, rb"\d+ \d+\r\n")

    def test_interrupt_ends_a_simple_agent_with_its_children(self):
        self.program('/bin/sleep 60 & echo "child $!"; wait')
        master, slave = self.terminal()
        with daemon(self.root, self.agent):
            client = self.start(slave)
            self.expect(master, b"\r\n")
            child = int(re.search(rb"child (\d+)", self.output).group(1))
            os.write(master, b"\x1a")
            os.write(master, b"\x03")
            self.assertNotEqual(client.wait(10), 0)
            for _ in range(100):
                try:
                    os.kill(child, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.02)
            else:
                self.fail("a child survived")
            self.assertEqual(command(self.root, "status")["status"], "online")

    def test_a_client_that_stops_reading_does_not_block_the_daemon(self):
        self.program("echo ready; exec /usr/bin/yes")
        master, slave = self.terminal()
        with daemon(self.root, self.agent):
            client = self.start(slave)
            self.expect(master, b"ready")
            client.send_signal(signal.SIGSTOP)
            time.sleep(0.5)
            leader = int(subprocess.run(["/usr/bin/pgrep", "-f", f"host.ts {self.project} "],
                                        capture_output=True, check=True, timeout=5).stdout.split()[0])
            os.kill(leader, signal.SIGKILL)
            time.sleep(0.2)
            started = time.monotonic()
            self.assertEqual(command(self.root, "status")["status"], "online")
            self.assertLess(time.monotonic() - started, 2)
            client.send_signal(signal.SIGCONT)


if __name__ == "__main__":
    unittest.main()
