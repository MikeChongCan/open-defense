"""Bursts of requests, and a reason for each session that ends with code 125."""
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest

from support import CLI, daemon, environment


class Sessions(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="od-session-", dir="/private/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.agent = self.root / "agent"

    def start(self, script):
        self.agent.write_text("#!/bin/sh\n" + script + "\n")
        self.agent.chmod(0o700)
        return subprocess.Popen([CLI, "run", "claude"], cwd=self.project, env=environment(self.root, self.agent),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_200_parallel_requests_each_get_a_decision(self):
        script = """i=0
while [ $i -lt 200 ]; do
  (/usr/bin/curl -q -s -o /dev/null -w '%{http_connect}' --max-time 40 "https://denied-$i.invalid/" > "code-$i") &
  i=$((i + 1))
done
wait
echo finished"""
        with daemon(self.root, self.agent):
            output, errors = self.start(script).communicate(timeout=55)
        self.assertIn(b"finished", output, errors)
        codes = [(self.project / f"code-{i}").read_text() for i in range(200)]
        self.assertEqual(codes, ["403"] * 200)
        with sqlite3.connect(self.root / "state/state.sqlite3") as db:
            self.assertEqual(db.execute("SELECT kind,allowed,count(*) FROM fact GROUP BY kind,allowed").fetchall(),
                             [(1, 0, 200)])
            self.assertEqual(db.execute("SELECT exit_code FROM session").fetchall(), [(0,)])

    def test_each_125_exit_has_a_reason(self):
        with daemon(self.root, self.agent):
            client = self.start("exit 125")
            _, errors = client.communicate(timeout=15)
            self.assertEqual(client.returncode, 125)
            self.assertIn(b"ended with code 125", errors)
            client = self.start('echo $$ > pid.new; mv pid.new pid; exec /bin/sleep 30')
            for _ in range(400):
                if (self.project / "pid").exists():
                    break
                time.sleep(0.025)
            helper = os.getpgid(int((self.project / "pid").read_text()))
            self.assertNotEqual(helper, os.getpgrp())
            os.kill(helper, signal.SIGKILL)
            _, errors = client.communicate(timeout=15)
            self.assertEqual(client.returncode, 125)
            self.assertIn(b"Session stopped", errors)
            (self.project / "pid").unlink()


if __name__ == "__main__":
    unittest.main()
