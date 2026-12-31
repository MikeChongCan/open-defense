"""A crash during the first start must not block the daemon or lose data."""
from pathlib import Path
import signal
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest

from support import command, daemon, environment, DAEMON

SOURCE = Path(__file__).resolve().parent / "store/crash.c"


class FirstStart(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="od-store-", dir="/private/tmp")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.state = self.root / "state"
        self.state.mkdir(mode=0o700)
        self.db = self.state / "state.sqlite3"
        self.journal = self.state / "state.sqlite3-journal"

    def private(self, path, data):
        path.write_bytes(data)
        path.chmod(0o600)

    def starts(self):
        with daemon(self.root):
            self.assertEqual(command(self.root, "status")["status"], "online")
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (2,))
            self.assertEqual(db.execute("SELECT agent,mode FROM policy ORDER BY agent").fetchall(), [(1, 1), (2, 1)])
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    def refuses(self):
        before = {path.name: path.read_bytes() for path in self.state.glob("state.sqlite3*")}
        result = subprocess.run([DAEMON], env=environment(self.root), capture_output=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"The policy in it is unknown", result.stderr)
        self.assertEqual({path.name: path.read_bytes() for path in self.state.glob("state.sqlite3*")}, before)

    def test_killed_first_start_recovers(self):
        program = self.root / "crash"
        subprocess.run(["/usr/bin/clang", "-Wall", "-Wextra", "-Werror", str(SOURCE), "-lsqlite3",
                        "-o", str(program)], check=True, timeout=30)
        for stage in ["before", "written", "spilled", "complete"]:
            with self.subTest(stage):
                for path in self.state.iterdir():
                    path.unlink()
                result = subprocess.run([program, stage, self.db], timeout=10)
                self.assertEqual(result.returncode, -signal.SIGKILL)
                # The real name must not exist before the policy is complete.
                self.assertFalse(self.db.exists())
                stage_file = self.state / "state.sqlite3.new"
                self.assertTrue(stage_file.exists())
                if stage == "spilled":
                    self.assertGreater(stage_file.stat().st_size, 4096)
                    self.assertTrue((self.state / "state.sqlite3.new-journal").exists())
                self.starts()
                self.assertFalse(stage_file.exists())

    def test_truncated_database_does_not_reset_the_policy(self):
        self.starts()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE policy SET mode=0")
        db.close()
        with open(self.db, "r+b") as file:
            file.truncate(0)
        self.refuses()

    def test_leftover_of_a_first_start_cannot_replace_the_policy(self):
        self.starts()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE policy SET mode=0 WHERE agent=2")
        db.close()
        self.private(self.state / "state.sqlite3.new", b"")
        with daemon(self.root):
            self.assertEqual(command(self.root, "status")["status"], "online")
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT mode FROM policy ORDER BY agent").fetchall(), [(1,), (0,)])

    def test_data_without_a_version_is_refused_and_kept(self):
        for statement in ["CREATE TABLE kept(value)", "PRAGMA application_id=7",
                          "CREATE TABLE kept(value); INSERT INTO kept VALUES(zeroblob(9000)); DROP TABLE kept",
                          "PRAGMA user_version=3"]:
            with self.subTest(statement):
                self.db.unlink(missing_ok=True)
                with sqlite3.connect(self.db) as db:
                    db.executescript(statement + ";")
                db.close()
                self.db.chmod(0o600)
                self.refuses()

    def test_empty_file_with_the_journal_of_real_data_is_refused(self):
        self.private(self.db, b"")
        header = bytes.fromhex("d9d505f920a163d7") + bytes(8) + (5).to_bytes(4, "big")
        self.private(self.journal, header + bytes(492))
        self.refuses()

    def test_damaged_file_is_refused(self):
        self.private(self.db, b"not a database" * 100)
        self.refuses()


if __name__ == "__main__":
    unittest.main()
