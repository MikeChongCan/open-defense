"""Test daemons never see a developer's home, agent settings or terminal."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import socket
from subprocess import DEVNULL, PIPE, Popen, TimeoutExpired
import time

# scripts/build-test makes this copy of the release. Only its account.mjs differs:
# it takes HOME as the account home, and refuses the home of a real user.
BUILD = Path(__file__).resolve().parents[1] / ".build/test"
RELEASE = BUILD.parent / "open-defense-daemon"
CLI = BUILD / "open-defense"
DAEMON = BUILD / "open-defense-daemon"


def environment(root, executable=None):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(root), "OD_STATE": str(root / "state")}
    if executable:
        env.update(OD_CLAUDE=str(executable), OD_CODEX=str(executable))
    return env


def connect(root):
    client = socket.socket(socket.AF_UNIX)
    client.settimeout(4)
    try:
        client.connect(str(root / "state/control.sock"))
    except BaseException:
        client.close()
        raise
    return client


def command(root, op, agent="", mode="", project="", ticket="", **extra):
    with connect(root) as client:
        frame = dict(v=1, op=op, agent=agent, mode=mode, project=project, ticket=ticket, **extra)
        client.sendall(json.dumps(frame, separators=(",", ":")).encode() + b"\n")
        with client.makefile("rb") as reader:
            return json.loads(reader.readline(512))


def private_home(root, agent, project):
    key = hashlib.sha256(str(project).encode()).hexdigest()[:32]
    return root / "state" / agent / "projects" / key


@contextmanager
def daemon(root, executable=None, program=DAEMON):
    env = environment(root, executable)
    # The daemon and CLI have separate environments. Plant a value on the
    # actual spawn path too, so a leaked daemon variable cannot go unnoticed.
    for name in ("OD_SYNTHETIC_HOST", "CLAUDE_CODE_OAUTH_TOKEN", "CODEX_API_KEY", "OPENAI_API_KEY"):
        env[name] = "OD-SYNTHETIC-DAEMON-MARKER"
    with Popen([program], env=env, cwd=root,
               stdin=DEVNULL, stdout=PIPE, stderr=PIPE) as process:
        try:
            for _ in range(200):
                if process.poll() is not None:
                    raise AssertionError("daemon exited before accepting clients")
                try:
                    if command(root, "status")["status"] == "online":
                        break
                except (FileNotFoundError, ConnectionRefusedError):
                    time.sleep(0.025)
            else:
                raise AssertionError("daemon did not become ready")
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(4)
                except TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise
