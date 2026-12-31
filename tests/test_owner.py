"""Exercise the sign-in harness with only a synthetic native executable."""
import fcntl
import os
from pathlib import Path
import pty
import subprocess
from tempfile import TemporaryDirectory
import termios
import unittest

from support import environment


class OwnerHarness(unittest.TestCase):
    def test_both_projects_and_tty_restoration(self):
        tests = Path(__file__).resolve().parent
        with TemporaryDirectory(prefix="od-harness-", dir="/private/tmp") as tmp:
            exe = Path(tmp) / "owner-agent"
            subprocess.run(["/usr/bin/clang", "-Wall", "-Wextra", "-Werror",
                            str(tests / "escape/owner-agent.c"), "-o", str(exe)], check=True)
            master, slave = pty.openpty()
            try:
                before = termios.tcgetattr(slave)
                result = subprocess.run([tests / "proof/owner"], env=environment(Path(tmp), exe),
                                        stdin=slave, stdout=slave, stderr=subprocess.PIPE, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                # Darwin sets PENDIN on re-entering canonical mode. A queue
                # query lets the kernel process it without consuming input.
                fcntl.ioctl(slave, termios.FIONREAD, bytes(4))
                self.assertEqual(termios.tcgetattr(slave), before)
                os.set_blocking(master, False)
                output = os.read(master, 8192)
                self.assertIn(b"Weaker login", output)
                for agent in (b"claude", b"codex"):
                    self.assertIn(b"Task output matched for " + agent, output)
                self.assertEqual(result.stderr.count(b"Contained."), 2)
            finally:
                os.close(slave)
                os.close(master)


if __name__ == "__main__":
    unittest.main()
