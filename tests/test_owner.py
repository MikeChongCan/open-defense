"""Exercise the sign-in harness with only a synthetic native executable."""
import fcntl
import os
from pathlib import Path
import pty
import subprocess
from tempfile import TemporaryDirectory
import termios
import unittest

from support import BUILD, environment


class OwnerHarness(unittest.TestCase):
    def test_missing_transport_stays_unknown_without_sign_in(self):
        check = Path(__file__).resolve().parent / "proof/owner"
        with TemporaryDirectory(prefix="od-harness-", dir="/private/tmp") as tmp:
            master, slave = pty.openpty()
            try:
                result = subprocess.run([check, "--transport-only"],
                                        env=dict(environment(Path(tmp), Path("/usr/bin/true")), OD_BUILD=str(BUILD)),
                                        stdin=slave, stdout=slave, stderr=subprocess.PIPE, timeout=20)
                self.assertEqual(result.returncode, 2, result.stderr)
                os.set_blocking(master, False)
                output = os.read(master, 8192)
                self.assertEqual(output.count(b"transport unknown"), 3)
                self.assertNotIn(b"Sign in", output)
                self.assertNotIn(b"Daemon online", output)
                self.assertNotIn(b"OD-SYNTHETIC-", output + result.stderr)
            finally:
                os.close(slave)
                os.close(master)

    def test_both_projects_and_tty_restoration(self):
        tests = Path(__file__).resolve().parent
        with TemporaryDirectory(prefix="od-harness-", dir="/private/tmp") as tmp:
            exe = Path(tmp) / "owner-agent"
            subprocess.run(["/usr/bin/clang", "-Wall", "-Wextra", "-Werror",
                            str(tests / "escape/owner-agent.c"), "-o", str(exe)], check=True)
            master, slave = pty.openpty()
            try:
                before = termios.tcgetattr(slave)
                result = subprocess.run([tests / "proof/owner"], env=dict(environment(Path(tmp), exe), OD_BUILD=str(BUILD)),
                                        stdin=slave, stdout=slave, stderr=subprocess.PIPE, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                # Darwin sets PENDIN on re-entering canonical mode. A queue
                # query lets the kernel process it without consuming input.
                fcntl.ioctl(slave, termios.FIONREAD, bytes(4))
                self.assertEqual(termios.tcgetattr(slave), before)
                os.set_blocking(master, False)
                output = os.read(master, 8192)
                for name in (b"CLAUDE_CODE_OAUTH_TOKEN", b"CODEX_API_KEY", b"OPENAI_API_KEY"):
                    self.assertIn(name + b" sent the masked test value", output)
                self.assertIn(b"Weaker login", output)
                self.assertNotIn(b"OD-SYNTHETIC-", output + result.stderr)
                for agent in (b"claude", b"codex"):
                    self.assertIn(b"Task output matched for " + agent, output)
                self.assertEqual(result.stderr.count(b"Contained."), 2)
            finally:
                os.close(slave)
                os.close(master)


if __name__ == "__main__":
    unittest.main()
