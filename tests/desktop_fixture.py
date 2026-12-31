"""Populate a new disposable QA state. This file is never bundled."""
from pathlib import Path
import sqlite3
import sys
import tempfile

from support import daemon


def populate(root, count=100_000):
    with daemon(root):
        pass
    with sqlite3.connect(root / "state/state.sqlite3") as db:
        db.executemany(
            "INSERT INTO session(id,agent,started_at,ended_at,exit_code,project,containment)"
            " VALUES(?, ?, unixepoch()-?, unixepoch(), 0, ?, ?)",
            ((i, i % 2 + 1, 30 - i,
              "Example " + str(i) if i != 24 else "A long project title " * 4 + "\u202eend\n",
              int(i % 3 == 0)) for i in range(1, 25)))
        db.executemany(
            "INSERT INTO fact(session_id,kind,allowed,recorded_at,host,method,source)"
            " VALUES(24,2,?,unixepoch(),?,?,?)",
            ((i % 2, "api.example.test" if i % 3 else "", "GET" if i % 3 else "", i % 3)
             for i in range(1, count + 1)))
        db.execute("INSERT INTO fact(session_id,kind,allowed,recorded_at,host,method,source)"
                   " VALUES(21,1,0,unixepoch(),'other.example.test','CONNECT',1)")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Usage: python3 -B tests/desktop_fixture.py")
    root = Path(tempfile.mkdtemp(prefix="od-desktop-", dir="/private/tmp"))
    populate(root)
    (root / "project").mkdir()
    # Always use a private executable, including for the uncontained check.
    # The proxy denies the synthetic destination. The plain run never connects.
    agent = root / "agent"
    agent.write_text("""#!/bin/sh
echo 'Press Return to record a request. Press Return again to finish.'
read first
if [ -n "$HTTPS_PROXY" ] || [ -n "$https_proxy" ]; then
  /usr/bin/curl -q -s --max-time 3 https://denied.invalid/ >/dev/null
fi
read second
exit 0
""")
    agent.chmod(0o700)
    print(root)
