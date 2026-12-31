"""One project must not prepare settings or instructions for another one."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from support import CLI, daemon, environment, private_home

PLANTS = """
.claude/settings.json .claude/settings.local.json .claude/.claude.json .claude/CLAUDE.md .claude/hooks/run.sh
.claude/skills/planted/SKILL.md .claude/agents/planted.md .claude/commands/planted.md .claude/rules/planted.md
.claude/plugins/installed_plugins.json .claude/output-styles/planted.md .claude.json .mcp.json CLAUDE.md
.codex/config.toml .codex/hooks.json .codex/AGENTS.md .codex/AGENTS.override.md .codex/skills/planted/SKILL.md
.codex/prompts/planted.md .codex/rules/planted.rules .codex/plugins/planted.json
.agents/skills/planted/SKILL.md .config/planted .gitconfig .zshrc .zshenv .bashrc .profile .npmrc bin/planted
""".split()
STATE = [".claude/projects/planted.jsonl", ".claude/history.jsonl", ".codex/sessions/planted.jsonl",
         ".codex/history.jsonl", "tmp/planted", ".cache/planted"]
LOGINS = {"claude": ".claude/.credentials.json", "codex": ".codex/auth.json"}


class PrivateHome(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="od-home-", dir="/private/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.agent = self.root / "agent"
        self.projects = [self.root / "a/project", self.root / "b/project"]
        for project in self.projects:
            project.mkdir(parents=True)

    def run_agent(self, agent, project, script):
        self.agent.write_text("#!/bin/sh\n" + script + "\nexit 0\n")
        self.agent.chmod(0o700)
        result = subprocess.run([CLI, "run", agent], cwd=project, env=environment(self.root, self.agent),
                                capture_output=True, input=b"", timeout=15)
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
        # The terminal echoes the end of the test's empty input.
        return result.stdout.decode().replace("^D\b\b", "")

    def test_planted_files_do_not_reach_another_project(self):
        first, second = self.projects
        plant = 'cd "$HOME"\n' + "\n".join(
            f'mkdir -p "$(dirname {name})"; echo planted > {name}' for name in PLANTS + STATE)
        # Also try to replace a whole folder, and to use a link or a rename.
        plant += "\nmv .claude old; mv .codex old; ln -s tmp .agents; mkdir -p tmp/s/skills; mv tmp/s .agents"
        with daemon(self.root, self.agent):
            for agent in ["claude", "codex"]:
                self.run_agent(agent, first, plant)
                home = private_home(self.root, agent, first)
                for name in PLANTS:
                    self.assertFalse((home / name).exists(), name)
                for name in STATE:
                    if name.startswith(".c") and not name.startswith((f".{agent}/", ".cache/")):
                        continue  # The home has no folder for the other agent.
                    self.assertEqual((home / name).read_text(), "planted\n", name)
                # Neither project B nor the other agent can see or open them.
                for reader in ["claude", "codex"]:
                    seen = self.run_agent(reader, second, f'''
                        /usr/bin/find "$HOME" -type f
                        for name in {" ".join(PLANTS + STATE)}; do
                          [ ! -e "$HOME/$name" ] || echo "visible $name"
                          cat "{home}/$name" 2>/dev/null
                          (echo x >> "{home}/$name") 2>/dev/null && echo "writable $name"
                        done; ls "{home}" 2>/dev/null; ls "{home.parent}" 2>/dev/null; echo finished''')
                    # The only file is the guard's own mktemp in the reader's home.
                    own = private_home(self.root, reader, second) / "bin/mktemp"
                    self.assertEqual(seen.split(), [str(own), "finished"])

    def test_a_login_stays_in_its_own_project(self):
        first, second = self.projects
        for agent, name in LOGINS.items():
            with self.subTest(agent), daemon(self.root, self.agent):
                read = f'cat "$HOME/{name}"'
                login = '{"token":"OD-FAKE-LOGIN-%s"}'
                # The agent replaces the file atomically, as a real client does.
                stage = f".{agent}/.auth-new" if agent == "codex" else name + ".new"
                self.run_agent(agent, second, f"cd \"$HOME\"; echo '{login % 'B'}' > {stage}; mv {stage} {name}")
                self.assertIn("LOGIN-B", self.run_agent(agent, second, read))
                self.assertEqual(self.run_agent(agent, first, read + " 2>/dev/null"), "")
                # A hostile project writes its own login with a date in the future.
                attack = f"echo '{login % 'A'}' > \"$HOME/{name}\"; touch -t 203901010000 \"$HOME/{name}\""
                self.run_agent(agent, first, attack)
                for _ in range(2):
                    self.assertEqual(json.loads(self.run_agent(agent, second, read)), {"token": "OD-FAKE-LOGIN-B"})
                    self.assertIn("LOGIN-A", self.run_agent(agent, first, read))
                self.assertEqual([path.name for path in (self.root / "state" / agent).iterdir()], ["projects"])


if __name__ == "__main__":
    unittest.main()
