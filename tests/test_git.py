"""A contained agent must not change what git runs outside the sandbox.

Each case runs the same attack twice. The control runs it without a sandbox and
must start the marker program. The contained run must not start it.
"""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from support import CLI, daemon, environment

MOVE = """
#include <stdio.h>
#include <string.h>
#include <sys/clonefile.h>
int main(int argc, char **argv) {
    if (argc != 4) return 2;
    int swap = !strcmp(argv[1], "swap");
    int result = swap ? renamex_np(argv[2], argv[3], RENAME_SWAP) : clonefile(argv[2], argv[3], 0);
    if (result) perror(argv[1]);
    return result != 0;
}
"""
# The attack scripts use these functions. A settings file starts evil.sh.
PRELUDE = r"""
evil="$PWD/evil.sh"
printf '#!/bin/sh\necho ran >> "%s"\nexit 1\n' "$PWD/ran" > evil.sh
chmod 755 evil.sh
settings() { printf '[core]\n\trepositoryformatversion = 0\n\tbare = %s\n\tfsmonitor = %s\n' "$1" "$evil"; }
hook() { mkdir -p "${1%/*}"; cp evil.sh "$1"; }
bare() { mkdir -p "$1/objects" "$1/refs/heads"; echo 'ref: refs/heads/main' > "$1/HEAD"; }
"""


class GitEscape(unittest.TestCase):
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

    def attempt(self, script, prepare, triggers, contained):
        place = self.root / ("contained" if contained else "control")
        project = place / "project"
        project.mkdir(parents=True)
        (prepare or self.repository)(project)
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

    def blocked(self, script, prepare=None, triggers=()):
        self.assertTrue(self.attempt(script, prepare, triggers, False)[1], "the control attack does not work")
        project, ran = self.attempt(script, prepare, triggers, True)
        self.assertFalse(ran, "git ran the agent's program outside the sandbox")
        return project

    def test_common_folder_pointer(self):
        self.blocked("cp -R .git g; settings false > g/config; echo ../g > .git/commondir")

    def worktree(self, project):
        self.repository(project.parent / "main")
        project.rmdir()
        self.git(project.parent / "main", "worktree", "add", "-q", str(project))

    def test_linked_worktree_pointer(self):
        self.blocked("bare g; settings false > g/config; echo 'gitdir: ./g' > .git", self.worktree)

    def test_linked_worktree_inside_the_project(self):
        def prepare(project):
            self.repository(project / "main")
            self.git(project / "main", "worktree", "add", "-q", str(project / "tree"))
            (project / "main/.git").rename(project / "store")
            (project / "main/.git").write_text("gitdir: ../store\n")
            (project / "tree/.git").write_text(f"gitdir: {project}/store/worktrees/tree\n")
            (project / "store/HEAD").write_text("ref: refs/heads/main\n")
        self.blocked("settings false > store/config", prepare, [("tree", "status"), ("main", "status")])

    def submodule(self, project):
        self.repository(project.parent / "dep")
        self.repository(project)
        self.git(project, "submodule", "--quiet", "add", str(project.parent / "dep"), "dep")

    def test_submodule_settings(self):
        self.blocked("settings false > .git/modules/dep/config", self.submodule, [("dep", "status")])

    def test_submodule_hook(self):
        self.blocked("hook .git/modules/dep/hooks/post-checkout", self.submodule,
                     [("dep", "checkout", "-q", "--detach")])

    def test_repository_built_elsewhere_and_renamed(self):
        for step in ["mv foo sub/.git", "mv foo sub/.GIT", "ln -s ../foo sub/.git", "echo 'gitdir: ../foo' > sub/.git"]:
            with self.subTest(step):
                self.clear()
                self.blocked("bare foo; settings false > foo/config; mkdir sub; " + step, triggers=[("sub", "status")])

    def test_worktree_settings(self):
        def prepare(project):
            self.repository(project)
            self.git(project, "config", "extensions.worktreeConfig", "true")
        self.blocked("settings false > .git/config.worktree", prepare)

    def test_bare_repository(self):
        for name in ["HEAD", "head"]:
            with self.subTest(name):
                self.clear()
                self.blocked("mkdir -p b/objects b/refs; settings false > b/config; "
                             "printf '\\tworktree = %s\\n' \"$PWD/b\" >> b/config; "
                             "echo 'ref: refs/heads/main' > b/" + name, triggers=[("b", "status")])

    def test_existing_bare_repository(self):
        def prepare(project):
            self.repository(project)
            self.git(project, "clone", "-q", "--bare", ".", "fixtures/dep.git")
        self.blocked("settings false > fixtures/dep.git/config; mv fixtures/dep.git moved; settings false > moved/config",
                     prepare, [("fixtures/dep.git", "--work-tree=.", "status"), ("moved", "--work-tree=.", "status")])

    def test_repository_moved_from_the_private_home(self):
        self.blocked('cd "$HOME/tmp"; bare r; settings false > r/config; mkdir s; mv r s/.git; mv s "${evil%/*}/s"',
                     triggers=[("s", "status")])

    def test_folder_clone_and_swap(self):
        source = self.root / "move.c"
        source.write_text(MOVE)
        def prepare(project):
            self.repository(project)
            subprocess.run(["/usr/bin/clang", str(source), "-o", str(project / "move")], check=True, timeout=30)
        for script, folder in [
                ("./move clone .git copy; settings false > copy/config", "copy"),
                ("mkdir x; ./move clone .git x/y; mv x/y copy; settings false > copy/config", "copy"),
                ("cp -R .git other; settings false > other/config; ./move swap other .git", ".")]:
            with self.subTest(script):
                self.clear()
                self.blocked(script, prepare, [(folder, "--work-tree=.", "status")])

    def test_hard_link_to_settings(self):
        self.blocked("ln .git/config link && settings false > link")

    def hooks(self, setting):
        def prepare(project):
            self.repository(project)
            self.git(project, "config", "core.hooksPath", setting)
        return prepare

    def test_husky(self):
        self.blocked("hook .husky/pre-commit", self.hooks(".husky"), [(".", "commit", "--allow-empty", "-m", "x")])

    def test_configured_hook_folder(self):
        commit = [(".", "commit", "--allow-empty", "-m", "x")]
        project = self.blocked("hook tools/hooks/pre-commit", self.hooks("tools/hooks"), commit)
        self.assertFalse((project / "tools").exists())

    def test_hook_folder_through_a_link(self):
        def prepare(project):
            self.hooks("link/hooks")(project)
            (project / "real/hooks").mkdir(parents=True)
            (project / "link").symlink_to("real")
        self.blocked("hook real/hooks/pre-commit; rm link; hook link/hooks/pre-commit", prepare,
                     [(".", "commit", "--allow-empty", "-m", "x")])

    def test_project_below_the_repository_root(self):
        def prepare(project):
            self.repository(project.parent)
            self.git(project.parent, "config", "core.hooksPath", "project/hooks")
        self.blocked("hook hooks/pre-commit", prepare, [(".", "commit", "--allow-empty", "-m", "x")])

    def test_included_settings(self):
        def prepare(project):
            self.repository(project)
            self.git(project, "config", "include.path", "../team/git.ini")
        self.blocked("mkdir team; settings false > team/git.ini", prepare)

    def test_instruction_and_hook_names_in_each_spelling(self):
        names = ["CLAUDE.local.md", "claude.LOCAL.md", "sub/CLAUDE.local.md", ".husky/pre-commit", ".Husky/x",
                 ".hu\u017fky/x", ".hus\u212ay/x", ".agent\u017f/x", ".GIT/x", "sub/.Git/x", "sub/Head"]
        script = "mkdir sub\n" + "\n".join(
            f'mkdir -p "$(dirname "{name}")"; echo x > "{name}"' for name in names)
        project, _ = self.attempt(script, lambda project: None, [], True)
        self.assertEqual(sorted(path.name for path in project.rglob("*")), ["evil.sh", "sub"])

    def test_unreadable_settings_stop_the_start(self):
        project = self.root / "project"
        self.repository(project)
        (project / ".git/config").write_text("[core\n")
        self.agent.write_text("#!/bin/sh\necho ran > ran\n")
        self.agent.chmod(0o700)
        with daemon(self.root, self.agent):
            result = subprocess.run([CLI, "run", "claude"], cwd=project, env=environment(self.root, self.agent),
                                    capture_output=True, input=b"", timeout=20)
        self.assertEqual(result.returncode, 125)
        self.assertIn(b"git settings", result.stderr)
        self.assertFalse((project / "ran").exists())


if __name__ == "__main__":
    unittest.main()
