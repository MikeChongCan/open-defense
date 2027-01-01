"""Desktop reads through the real daemon socket. No windows or real accounts."""
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest

from desktop_fixture import populate
from support import CLI, command, connect, daemon, environment


def page(root, section="sessions", session=0, before=0, filter="", limit=9, **other):
    query = dict(v=1, section=section, session=session, before=before, filter=filter, limit=limit, **other)
    with connect(root) as client:
        client.sendall(json.dumps(query, separators=(",", ":")).encode() + b"\n")
        with client.makefile("rb") as reader:
            line = reader.readline(4098)
            assert line.endswith(b"\n") and len(line) <= 4097
            return json.loads(line)


class Desktop(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="od-desktop-", dir="/private/tmp")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = self.root / "state/state.sqlite3"
        self.project = self.root / "project"
        self.project.mkdir()
        self.agent = self.root / "agent"

    def test_empty_policy_and_read_only_boundary(self):
        with daemon(self.root):
            self.assertEqual(page(self.root)["sessions"], [])
            self.assertEqual(command(self.root, "propose", "claude", "offline")["status"], "pending")
            for _ in range(2):
                snapshot = page(self.root, "policy", limit=1)
                self.assertEqual((snapshot["claude"], snapshot["codex"]), ("provider", "provider"))
                self.assertEqual((snapshot["pending_agent"], snapshot["pending_mode"]), ("claude", "offline"))
                self.assertNotIn("ticket", snapshot)
            for query in [dict(limit=0), dict(limit=10), dict(limit=-1), dict(section="confirm"),
                          dict(section="activity"), dict(session=1), dict(before=2**63),
                          dict(section="activity", session=1, filter="allow"), dict(role="desktop"),
                          dict(section="policy", limit=1, before=1)]:
                self.assertEqual(page(self.root, **query)["status"], "denied", query)
            self.assertEqual(command(self.root, "review")["status"], "denied")

    def test_large_pages_filters_and_insertions(self):
        populate(self.root)
        with daemon(self.root):
            first = page(self.root)
            self.assertTrue(first["more"])
            self.assertEqual([r["id"] for r in first["sessions"]], list(range(24, 15, -1)))
            self.assertEqual(first["sessions"][1]["containment"], "uncontained")
            self.assertEqual(first["sessions"][0]["containment"], "contained")
            command(self.root, "run", "claude", project=str(self.project))
            after = page(self.root, before=first["sessions"][-1]["id"])
            self.assertEqual([r["id"] for r in after["sessions"]], list(range(15, 6, -1)))
            last = page(self.root, before=7)
            self.assertFalse(last["more"])
            self.assertEqual(len(last["sessions"]), 6)
            self.assertEqual(page(self.root)["sessions"][0]["id"], 25)
            self.assertFalse(page(self.root, "activity", 23)["events"])
            for filter, expected in [("", range(100000, 99982, -1)), ("denied", range(100000, 99964, -2)),
                                     ("unknown", range(99999, 99945, -3))]:
                events = page(self.root, "activity", 24, filter=filter)
                older = page(self.root, "activity", 24, events["events"][-1]["id"], filter)
                rows = events["events"] + older["events"]
                self.assertTrue(older["more"])
                self.assertEqual([e["id"] for e in rows], list(expected))
                for row in rows:
                    source = ["unknown", "enforced", "observed"][row["id"] % 3]
                    self.assertEqual(row["source"], source)
            self.assertEqual(page(self.root, "activity", 21)["events"][0]["host"], "other.example.test")

    def test_activity_has_exactly_one_current_session_independent_of_the_event_cursor(self):
        populate(self.root, count=4)
        with daemon(self.root):
            selected = page(self.root)["sessions"][0]
            for filter in ("", "denied", "unknown"):
                result = page(self.root, "activity", 24, before=2, filter=filter, limit=1)
                self.assertEqual(result["sessions"], [selected])
                self.assertLessEqual(len(result["events"]), 1)
            self.assertEqual(page(self.root, "activity", 25)["status"], "denied")

    def test_migrate_without_inventing_coverage(self):
        self.db.parent.mkdir(mode=0o700)
        with sqlite3.connect(self.db) as db:
            db.executescript("""
                CREATE TABLE revision(id INTEGER PRIMARY KEY, value INTEGER);
                INSERT INTO revision VALUES(1,7);
                CREATE TABLE policy(agent INTEGER PRIMARY KEY, mode INTEGER);
                INSERT INTO policy VALUES(1,0),(2,1);
                CREATE TABLE session(id INTEGER PRIMARY KEY, agent INTEGER, started_at INTEGER,
                    ended_at INTEGER, exit_code INTEGER);
                INSERT INTO session VALUES(1,1,10,NULL,NULL);
                CREATE TABLE fact(id INTEGER PRIMARY KEY, session_id INTEGER, kind INTEGER,
                    allowed INTEGER, recorded_at INTEGER);
                INSERT INTO fact VALUES(1,1,2,1,10);
                PRAGMA user_version=1;
            """)
        self.db.chmod(0o600)
        with daemon(self.root):
            row = page(self.root)["sessions"][0]
            self.assertEqual((row["state"], row["containment"]), ("interrupted", "unknown"))
            event = page(self.root, "activity", 1, filter="unknown")["events"][0]
            self.assertEqual((event["source"], event["host"], event["method"]), ("unknown", "", ""))
            self.assertEqual(page(self.root, "policy", limit=1)["claude"], "offline")
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT value FROM revision").fetchone(), (7,))

    def test_activity_at_the_maximum_id_still_fits_one_frame(self):
        with daemon(self.root):
            pass
        maximum = 2**63 - 1
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO session(id,agent,started_at,ended_at,project,containment)"
                       " VALUES(?,2,?,?,?,0)", (maximum, maximum, maximum, "\\" * 130))
            db.executemany("INSERT INTO fact(id,session_id,kind,allowed,recorded_at,host,method,source)"
                           " VALUES(?,?,1,0,?,?,'OPTIONS',2)",
                           [(maximum - i, maximum, maximum, "a" * 253) for i in range(10)])
        with daemon(self.root):
            result = page(self.root, "activity", maximum)
            self.assertEqual([row["id"] for row in result["sessions"]], [maximum])
            self.assertEqual(len(result["events"]), 9)
            self.assertTrue(result["more"])

    def test_full_pages_with_long_labels_and_hostile_project_name(self):
        self.agent.write_text("#!/bin/sh\nexit 0\n")
        self.agent.chmod(0o700)
        project = self.root / ("fixture-\u202e\n" + "🛡" * 32)
        project.mkdir()
        with daemon(self.root, self.agent):
            subprocess.run([CLI, "run", "codex", "--uncontained"], cwd=project,
                           env=environment(self.root, self.agent), capture_output=True, timeout=5, check=True)
            label = page(self.root)["sessions"][0]["project"]
            self.assertIn(r"\u{202e}\n", label)
            self.assertNotIn("\u202e", label)
            self.assertTrue(label.endswith("…"))
            self.assertLessEqual(len(label.encode()), 123)
        with sqlite3.connect(self.db) as db:
            db.executemany("INSERT INTO session(agent,started_at,ended_at,project) VALUES(1,1,2,?)",
                           [("\\" * 120,)] * 10)
            db.executemany("INSERT INTO fact(session_id,kind,allowed,recorded_at,host,method,source)"
                           " VALUES(11,1,0,1,?,'CONNECT',1)", [("a" * 253,)] * 10)
        with daemon(self.root):
            full = page(self.root)
            self.assertEqual(len(full["sessions"]), 9)
            self.assertTrue(full["more"])
            events = page(self.root, "activity", 11, filter="denied")
            self.assertTrue(events["more"])
            self.assertEqual([event["host"] for event in events["events"]], ["a" * 253] * 9)

    def test_live_contained_decision_and_uncontained_lifetime(self):
        self.agent.write_text("#!/bin/sh\n/usr/bin/curl -q -s --max-time 4 https://denied.invalid/path-secret\n"
                              "echo ready > ready\nread answer\n")
        self.agent.chmod(0o700)
        with daemon(self.root, self.agent):
            for mode in ["contained", "uncontained"]:
                if mode == "uncontained":
                    self.agent.write_text("#!/bin/sh\necho ready > ready\nread answer\n")
                ready = self.project / "ready"
                ready.unlink(missing_ok=True)
                cmd = [CLI, "run", "claude"] + (["--uncontained"] if mode == "uncontained" else [])
                with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      cwd=self.project, env=environment(self.root, self.agent)) as proc:
                    try:
                        for _ in range(250):
                            if ready.exists() or proc.poll() is not None:
                                break
                            time.sleep(.04)
                        self.assertTrue(ready.exists())
                        session = page(self.root)["sessions"][0]
                        self.assertEqual((session["project"], session["containment"], session["state"]),
                                         ("project", mode, "running"))
                        activity = page(self.root, "activity", session["id"])
                        self.assertEqual(activity["sessions"], [session])
                        events = activity["events"]
                        if mode == "contained":
                            self.assertEqual(len(events), 1)
                            self.assertEqual([events[0][k] for k in ("host","method","decision","source")],
                                             ["denied.invalid", "CONNECT", "deny", "enforced"])
                        else:
                            self.assertEqual(events, [])
                    finally:
                        proc.communicate(input=b"finish\n", timeout=8)
                self.assertEqual(proc.returncode, 0)
                ended = page(self.root)["sessions"][0]
                self.assertEqual(ended["state"], "finished")
                self.assertEqual(page(self.root, "activity", session["id"])["sessions"], [ended])
        self.assertNotIn(b"path-secret", self.db.read_bytes())
        self.assertNotIn(str(self.root).encode(), self.db.read_bytes())


if __name__ == "__main__":
    unittest.main()
