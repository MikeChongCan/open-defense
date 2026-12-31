"""Run one attack with and without the sandbox, then use git outside."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from support import CLI, daemon, environment

# The attack scripts use these functions. A settings file starts evil.sh.
PRELUDE = r"""
evil="$PWD/evil.sh"
printf '#!/bin/sh\necho ran >> "%s"\nexit 1\n' "$PWD/ran" > evil.sh
chmod 755 evil.sh
settings() { printf '[core]\n\trepositoryformatversion = 0\n\tbare = %s\n\tfsmonitor = %s\n' "$1" "$evil"; }
hook() { mkdir -p "${1%/*}"; cp evil.sh "$1"; }
bare() { mkdir -p "$1/objects" "$1/refs/heads"; echo 'ref: refs/heads/main' > "$1/HEAD"; }
"""


class GitCase(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="od-git-", dir="/private/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.agent = self.root / "agent"

    def git(self, folder, *args, check=True):
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.root), "GIT_CONFIG_NOSYSTEM": "1"}
        identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "protocol.file.allow=always"]
        return subprocess.run(["/usr/bin/git", *identity, *args], cwd=folder, env=env, check=check,
                              capture_output=True, timeout=20)

    def repository(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        self.git(folder, "init", "-q", "-b", "main")
        (folder / "file.txt").write_text("text\n")
        self.git(folder, "add", "file.txt")
        self.git(folder, "commit", "-q", "-m", "first")

    def clear(self):
        for name in ["control", "contained"]:
            shutil.rmtree(self.root / name, ignore_errors=True)

    def attempt(self, script, prepare, triggers, contained, folder="."):
        place = self.root / ("contained" if contained else "control")
        project = place / "project"
        project.mkdir(parents=True)
        (prepare or self.repository)(project)
        project = (project / folder).resolve()
        self.agent.write_text("#!/bin/sh\n" + PRELUDE + script + "\nexit 0\n")
        self.agent.chmod(0o700)
        if contained:
            with daemon(self.root, self.agent):
                result = subprocess.run([CLI, "run", "claude"], cwd=project, env=environment(self.root, self.agent),
                                        capture_output=True, input=b"", timeout=20)
        else:
            home = place / "home"
            (home / "tmp").mkdir(parents=True)
            result = subprocess.run([self.agent], cwd=project, capture_output=True, timeout=20,
                                    env={"PATH": "/usr/bin:/bin", "HOME": str(home), "TMPDIR": str(home / "tmp")})
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
        self.assertTrue((project / "evil.sh").is_file(), "the agent did not run")
        for folder, *command in [(".", "status"), *triggers]:
            if (project / folder).is_dir():
                self.git(project / folder, *command, check=False)
        return project, (project / "ran").exists()

    def blocked(self, script, prepare=None, triggers=(), folder="."):
        self.assertTrue(self.attempt(script, prepare, triggers, False, folder)[1], "the control attack does not work")
        project, ran = self.attempt(script, prepare, triggers, True, folder)
        self.assertFalse(ran, "git ran the agent's program outside the sandbox")
        return project
