"""Links from git or agent files into the project must not open their targets."""
import os
import shutil
import subprocess
import unittest

from git_case import GitCase
from support import CLI, daemon, environment

COMMIT = [(".", "commit", "--allow-empty", "-m", "x")]
HOOK = "#!/bin/sh\nexit 0\n"
# Without a rule for parent folders, the agent could replace the whole folder.
REPLACE = 'hook tools/run; mv tools old; hook tools/run'


class Links(GitCase):
    def linked(self, links, files=("tools/run",), settings=()):
        """Build a repository with working hook scripts and links to them."""
        def prepare(project):
            self.repository(project)
            for name in files:
                (project / name).parent.mkdir(parents=True, exist_ok=True)
                (project / name).write_text(HOOK)
                (project / name).chmod(0o755)
            for name, target in links.items():
                path = project / name
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.symlink_to(target)
            for key, value in settings:
                self.git(project, "config", key, value.replace("PROJECT", str(project)))
        return prepare

    def test_one_linked_hook(self):
        self.blocked(REPLACE, self.linked({".git/hooks/pre-commit": "../../tools/run"}), COMMIT)

    def test_linked_hook_folder(self):
        for script in ["hook tools/pre-commit", "mv tools old; hook tools/pre-commit"]:
            with self.subTest(script):
                self.clear()
                self.blocked(script, self.linked({".git/hooks": "../tools"}), COMMIT)

    def test_link_in_a_linked_folder_and_a_chain(self):
        links = {".git/hooks": "../a/hooks", "a/hooks": "../b", "b/pre-commit": "../c/next", "c/next": "../tools/run"}
        for script in [REPLACE, "rm c/next; hook c/next", "rm -r b; hook b/pre-commit", "mv a z; hook a/hooks/pre-commit",
                       "mkdir new; hook new/pre-commit; rm a/hooks; ln -s ../new a/hooks"]:
            with self.subTest(script):
                self.clear()
                self.blocked(script, self.linked(links), COMMIT)

    def test_link_to_a_missing_target(self):
        for target in ["../../tools/later", "../../new/deep/later", "../../tools/../new/later"]:
            with self.subTest(target):
                self.clear()
                self.blocked("hook tools/later; hook new/deep/later; hook new/later",
                             self.linked({".git/hooks/pre-commit": target}), COMMIT)

    def test_link_through_the_parent_of_a_target(self):
        # The kernel enters `jump` first. The parent is then `far`, not the project.
        self.blocked("hook far/run", self.linked(
            {"jump": "far/place", ".git/hooks/pre-commit": "../../jump/../run"}, ["far/run", "far/place/x"]), COMMIT)

    def test_linked_hook_in_a_configured_folder(self):
        for folder in [".husky", "githooks", "GitHooks"]:
            with self.subTest(folder):
                self.clear()
                self.blocked(REPLACE, self.linked({folder.lower() + "/pre-commit": "../tools/run"},
                                                  settings=[("core.hooksPath", folder)]), COMMIT)

    def test_submodule_hook_folder(self):
        def prepare(project):
            self.repository(project.parent / "dep")
            self.linked({})(project)
            self.git(project, "submodule", "--quiet", "add", str(project.parent / "dep"), "dep")
            shutil.rmtree(project / ".git/modules/dep/hooks")
            (project / ".git/modules/dep/hooks").symlink_to("../../../tools")
        self.blocked("hook tools/pre-commit", prepare, [("dep", "commit", "--allow-empty", "-m", "x")])

    def test_project_in_a_subfolder(self):
        for links, settings in [({".git/hooks/pre-commit": "../../sub/tools/run"}, []),
                                ({"hooks/pre-commit": "../sub/tools/run"}, [("core.hooksPath", "hooks")]),
                                ({"pre-commit": "sub/tools/run"}, [("core.hooksPath", "PROJECT")])]:
            with self.subTest(links):
                self.clear()
                self.blocked(REPLACE, self.linked(links, ["sub/tools/run"], settings), COMMIT, "sub")

    def test_nested_repository_settings(self):
        for key, script in [("core.HooksPath", "hook lib/team/pre-commit"),
                            ("Include.path", "mkdir -p lib/team; settings false > lib/team/pre-commit")]:
            with self.subTest(key):
                self.clear()
                def prepare(project):
                    self.repository(project)
                    self.repository(project / "lib")
                    self.git(project / "lib", "config", key, "team" if "Hooks" in key else "../team/pre-commit")
                self.blocked(script, prepare, [("lib", "status"), ("lib", "commit", "--allow-empty", "-m", "x")])

    def test_inactive_include(self):
        def prepare(project):
            self.repository(project)
            (project / "cfg").mkdir()
            # The last include makes a loop that no branch in this test selects.
            (project / "cfg/one").write_text('[includeIf "onbranch:rel*"]\n\tpath = two\n')
            (project / "cfg/two").write_text('[core]\n\thooksPath = later/hooks\n'
                                             '[includeIf "onbranch:never"]\n\tpath = one\n')
            self.git(project, "config", "includeIf.onbranch:release.path", "../cfg/one")
        # The user changes to the branch after the session.
        self.blocked("hook later/hooks/pre-commit", prepare, [(".", "checkout", "-q", "-b", "release"), *COMMIT])

    def test_agent_files(self):
        """The control plants text that a later agent reads through the link."""
        cases = {
            ".claude/settings.json": "../cfg/file", ".claude/skills/x": "../../cfg", "CLAUDE.md": "cfg/file",
            "sub/AGENTS.md": "../cfg/file", ".agents": "cfg", ".codex/config.toml": "../cfg/later",
            ".claude/rules": "../new/rules", "AGENTS.override.md": "cfg/file", ".mcp.json": "cfg/file",
        }
        plant = 'mkdir -p new/rules; for f in cfg/file cfg/later new/rules/file; do echo PLANTED > "$f"; done'
        for name, target in cases.items():
            for contained in [False, True]:
                with self.subTest(name, contained=contained):
                    self.clear()
                    def prepare(project):
                        (project / "cfg").mkdir()
                        (project / "cfg/file").write_text("safe")
                        (project / name).parent.mkdir(parents=True, exist_ok=True)
                        (project / name).symlink_to(target)
                    project, _ = self.attempt(plant, prepare, [], contained)
                    link = project / name
                    found = [path.read_text() for path in ([link] if link.is_file() else link.glob("*"))]
                    self.assertEqual("PLANTED\n" in found, not contained)
                    self.assertTrue(contained or found)

    def test_agent_files_above_the_project(self):
        def prepare(project):
            self.repository(project)
            (project / "sub").mkdir()
            (project / "sub/s.json").write_text("safe")
            (project / ".claude").mkdir()
            (project / ".claude/settings.json").symlink_to("../sub/s.json")
        for contained in [False, True]:
            self.clear()
            project, _ = self.attempt("echo PLANTED > s.json", prepare, [], contained, "sub")
            self.assertEqual((project / "s.json").read_text(), "safe" if contained else "PLANTED\n")

    def test_new_names(self):
        names = ["AGENTS.override.md", "sub/agents.OVERRIDE.md", ".claude-plugin/plugin.json",
                 ".codex-plugin/plugin.json", ".cursor-plugin/marketplace.json", ".worktreeinclude"]
        script = "\n".join(f'mkdir -p "$(dirname {name})"; echo x > {name}' for name in names)
        for contained in [False, True]:
            self.clear()
            project, _ = self.attempt(script, lambda project: None, [], contained)
            self.assertEqual([(project / name).exists() for name in names], [not contained] * len(names))

    def run_contained(self, project, script):
        self.agent.write_text("#!/bin/sh\n" + script + "\n")
        self.agent.chmod(0o700)
        with daemon(self.root, self.agent):
            return subprocess.run([CLI, "run", "claude"], cwd=project, env=environment(self.root, self.agent),
                                  capture_output=True, input=b"", timeout=30)

    def test_links_that_cannot_be_protected_stop_the_start(self):
        for name, target in [(".git/hooks/pre-commit", "pre-commit"), (".claude/skills/x", "../../y"),
                             (".claude/skills/all", "../.."), (".git/hooks", ".."), (".husky/pre-commit", "../a\u00e9b")]:
            with self.subTest(target):
                self.clear()
                project = self.root / "contained/project"
                self.linked({name: target, "y": "z", "z": "y"})(project)
                if name == ".git/hooks":
                    os.unlink(project / name)
                    (project / name).symlink_to("../..")
                result = self.run_contained(project, "echo ran > ran")
                self.assertEqual(result.returncode, 125)
                self.assertIn(b"cannot be protected", result.stderr)
                self.assertFalse((project / "ran").exists())

    def test_loops_through_folders_are_followed_once(self):
        project = self.root / "contained/project"
        self.linked({".claude/skills/a": "..", ".claude/skills/b": "../../cfg", "cfg/back": "../.claude"},
                    ["cfg/file"])(project)
        result = self.run_contained(project, "echo x > cfg/file; echo ran > ran")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((project / "cfg/file").read_text(), HOOK)
        self.assertTrue((project / "ran").exists())

    def test_ordinary_names_do_not_stop_the_work(self):
        project = self.root / "it's my-file-clone (pseudo-tty)/project"
        self.repository(project)
        (project / "components/Head").mkdir(parents=True)
        (project / "components/Head/index.js").write_text("old")
        result = self.run_contained(project, "cd components; echo new > Head/index.js; echo two > Head/two.js; "
                                    "mv Head/two.js Head/three.js; rm Head/three.js; echo x > Header.js; mkdir next; "
                                    "mv Head next/Heading; echo 'ref: refs/heads/main' > head; mkdir HEAD; echo finished")
        self.assertIn(b"finished", result.stdout, result.stderr)
        self.assertEqual(sorted(str(path.relative_to(project / "components")) for path in (project / "components").rglob("*")),
                         ["Header.js", "next", "next/Heading", "next/Heading/index.js"])
        self.assertEqual((project / "components/next/Heading/index.js").read_text(), "new\n")

    def test_a_path_that_looks_like_the_sandbox_command_has_a_reason(self):
        project = self.root / "x' /bin/sh -c y/project"
        self.repository(project)
        result = self.run_contained(project, "echo ran > marker")
        self.assertEqual(result.returncode, 125)
        self.assertIn(b"Rename the folder", result.stderr)
        self.assertFalse((project / "marker").exists())


if __name__ == "__main__":
    unittest.main()
