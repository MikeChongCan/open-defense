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
                    self.assertEqual(seen.split(), ["finished"])

    def test_only_the_login_is_shared(self):
        first, second = self.projects
        for agent, name in LOGINS.items():
            with self.subTest(agent), daemon(self.root, self.agent):
                saved = json.dumps({"token": "OD-FAKE-LOGIN-1"})
                # The agent replaces the file atomically, as a real client does.
                stage = "auth-new" if agent == "codex" else "credentials.json.new"
                self.run_agent(agent, first, f"cd \"$HOME\"; echo '{saved}' > .{agent}/.{stage}; "
                               f"chmod 600 .{agent}/.{stage}; mv .{agent}/.{stage} {name}")
                self.assertEqual(json.loads(self.run_agent(agent, second, f'cat "$HOME/{name}"')), json.loads(saved))
                # A refreshed login goes back to the first project.
                self.run_agent(agent, second, f"echo '{{\"token\":\"OD-FAKE-LOGIN-2\"}}' > \"$HOME/{name}\"")
                self.assertIn("OD-FAKE-LOGIN-2", self.run_agent(agent, first, f'cat "$HOME/{name}"'))
                shared = self.root / "state" / agent / "login"
                self.assertEqual([path.name for path in shared.iterdir()], ["login.json"])
                self.assertEqual((shared / "login.json").stat().st_mode & 0o777, 0o600)
                other = "codex" if agent == "claude" else "claude"
                self.assertEqual(self.run_agent(other, first, f'cat "$HOME/{name}" "{shared}/login.json" 2>/dev/null'), "")
                # Only a small JSON object can be a login. A link is never followed.
                for bad in [f'rm "{name}"; ln -s "$HOME/tmp/x" "{name}"; echo "{{}}" > tmp/x', f'echo text > {name}',
                            f'/usr/bin/head -c 300000 /dev/zero > {name}']:
                    self.run_agent(agent, first, 'cd "$HOME"; ' + bad)
                    self.assertIn("OD-FAKE-LOGIN-2", self.run_agent(agent, second, f'cat "$HOME/{name}"'))
                # Signing out in one project signs out of all of them.
                self.run_agent(agent, second, f'rm "$HOME/{name}"')
                self.assertFalse((shared / "login.json").exists())


if __name__ == "__main__":
    unittest.main()
