"""Large link trees, checkouts, hard links and repositories around the project."""
import os
import subprocess
import unittest

from git_case import GitCase
from support import CLI, daemon, environment

COMMIT = [(".", "commit", "--allow-empty", "-m", "x")]
HOOK = "#!/bin/sh\nexit 0\n"


def put(path, text=HOOK):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


class Shapes(GitCase):
    def session(self, project, script):
        self.agent.write_text("#!/bin/sh\n" + script + "\necho finished\n")
        self.agent.chmod(0o700)
        with daemon(self.root, self.agent):
            return subprocess.run([CLI, "run", "claude"], cwd=project, env=environment(self.root, self.agent),
                                  capture_output=True, input=b"", timeout=30)

    def packages(self, project, folder, store, count):
        for i in range(count):
            package = project / store / f"p{i}@1.0.{i}/node_modules/p{i}"
            put(package / "index.js", "safe")
            link = project / folder / f"node_modules/p{i}"
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(os.path.relpath(package, link.parent))

    def test_many_links_inside_a_skill(self):
        project = self.root / "project"
        self.packages(project, ".claude/skills/s", ".claude/skills/s/node_modules/.pnpm", 500)
        result = self.session(project, "echo x > work; echo x > .claude/skills/s/node_modules/p7/index.js")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((project / "work").exists())
        self.assertEqual((project / ".claude/skills/s/node_modules/p7/index.js").read_text(), "safe")

    def test_many_links_from_a_skill_to_a_shared_store(self):
        project = self.root / "project"
        self.packages(project, ".claude/skills/s", "node_modules/.pnpm", 1500)
        (project / "src").mkdir()
        result = self.session(project, """echo x > src/work; mkdir node_modules/own
            for i in 0 700 1499; do echo x > node_modules/.pnpm/p$i@1.0.$i/node_modules/p$i/index.js; done
            mv node_modules/.pnpm old; mv node_modules old""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((project / "src/work").exists() and (project / "node_modules/own").exists())
        self.assertEqual({path.read_text() for path in project.glob("node_modules/.pnpm/*/node_modules/*/index.js")}, {"safe"})

    def separate(self, project, count):
        for i in range(count):
            put(project / f"folder{i}/file", "safe")
            (project / ".claude/rules").mkdir(parents=True, exist_ok=True)
            (project / f".claude/rules/{i}").symlink_to(f"../../folder{i}/file")

    def test_many_separate_targets(self):
        project = self.root / "project"
        self.separate(project, 500)
        result = self.session(project, "echo x > folder9/new; echo x > folder499/file; echo x > folder4999; "
                              "mv folder9 old; mv folder0/file folder9/file; echo x > folder0/file")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((project / "folder9/new").exists() and (project / "folder4999").exists())
        self.assertEqual({path.read_text() for path in project.glob("folder*/file")}, {"safe"})
        self.assertEqual(len(list(project.glob("folder*/file"))), 500)

    def test_a_crowded_folder_is_closed_as_a_whole(self):
        project = self.root / "project"
        self.packages(project, ".claude/skills/s", "node_modules/.pnpm", 2100)
        result = self.session(project, "echo x > node_modules/new; echo x > node_modules/.pnpm/new")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((project / "node_modules/new").exists())
        self.assertFalse((project / "node_modules/.pnpm/new").exists())

    def test_links_that_are_too_many_have_a_reason(self):
        project = self.root / "project"
        self.separate(project, 2001)
        result = self.session(project, "echo x > work")
        self.assertEqual(result.returncode, 125)
        self.assertIn(b"too many links", result.stderr)
        self.assertFalse((project / "work").exists())

    def test_checkouts_are_project_files_with_protected_settings(self):
        project = self.root / "project"
        self.repository(project)
        tree = project / ".claude/worktrees/w"
        self.git(project, "worktree", "add", "-q", str(tree))
        put(project / ".claude/settings.json", "safe")
        put(tree / ".claude/settings.json", "safe")
        put(tree / "CLAUDE.md", "safe")
        self.packages(project, ".claude/worktrees/w", "store", 1500)
        pointer = (tree / ".git").read_text()
        closed = [".claude/settings.json", ".claude/worktree", ".claude/worktrees.json", ".claude/new/x",
                  ".claude/worktrees/w/.claude/settings.json", ".claude/worktrees/w/.claude/new", ".claude/worktrees/w/.git",
                  ".claude/worktrees/w/CLAUDE.md", ".claude/worktrees/w/.mcp.json", ".claude/worktrees/w/.husky/x",
                  ".claude/worktrees/new/.claude/x", ".claude/worktrees/w/b/HEAD"]
        result = self.session(project, "\n".join(f'mkdir -p "$(dirname {name})"; echo x > {name}' for name in closed) + """
            cd .claude/worktrees/w; echo changed > file.txt; mkdir src; echo x > src/new; echo x > store/p3@1.0.3/x
            cd ../..; mv worktrees old; mv settings.json worktrees/settings.json; rmdir worktrees
            cd ..; mv .claude old; ln -s src .claude/link""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((tree / "file.txt").read_text(), "changed\n")
        self.assertTrue((tree / "src/new").exists())
        self.assertEqual((tree / ".git").read_text(), pointer)
        safe = {".claude/settings.json", ".claude/worktrees/w/.claude/settings.json", ".claude/worktrees/w/CLAUDE.md"}
        for name in closed:
            if name in safe:
                self.assertEqual((project / name).read_text(), "safe")
            elif not name.endswith("w/.git"):
                self.assertFalse((project / name).exists(), name)
        self.assertEqual({path.name for path in (project / ".claude").iterdir()}, {"settings.json", "worktrees"})

    def hard_link(self, name, settings=(), other="tools/deep/run"):
        def prepare(project):
            self.repository(project)
            for key, value in settings:
                self.git(project, "config", key, value)
            put(project / other)
            (project / name).parent.mkdir(parents=True, exist_ok=True)
            (project / name).unlink(missing_ok=True)
            os.link(project / other, project / name)
        return prepare

    def test_hard_linked_hooks(self):
        for name, settings in [(".git/hooks/pre-commit", []), (".husky/pre-commit", [("core.hooksPath", ".husky")]),
                               ("team/pre-commit", [("core.hooksPath", "team")])]:
            with self.subTest(name):
                self.clear()
                # Write into the same file. A new file would not change the hook.
                self.blocked("cat evil.sh > tools/deep/run; ln tools/deep/run again; cat evil.sh > again",
                             self.hard_link(name, settings), COMMIT)

    def test_hard_linked_agent_files_and_packages(self):
        for contained in [False, True]:
            self.clear()
            def prepare(project):
                self.hard_link(".claude/settings.json")(project)
                put(project / "a/one", "package")
                os.link(project / "a/one", project / "a/two")
            project, _ = self.attempt("echo PLANTED > tools/deep/run; echo new > a/one", prepare, [], contained)
            self.assertEqual((project / ".claude/settings.json").read_text(), HOOK if contained else "PLANTED\n")
            self.assertEqual((project / "a/two").read_text(), "new\n")

    def test_settings_beside_the_project(self):
        def linked(project):
            self.repository(project)
            put(project / "pkg/s.json", "safe")
            put(project / "pkg/hard.json", "safe")
            (project / "other/deep/.claude").mkdir(parents=True)
            (project / "other/deep/.claude/settings.json").symlink_to("../../../pkg/s.json")
            os.link(project / "pkg/hard.json", project / "other/deep/.claude/hard.json")
        for contained in [False, True]:
            self.clear()
            project, _ = self.attempt("echo PLANTED > s.json; echo PLANTED > hard.json", linked, [], contained, "pkg")
            for name in ["s.json", "hard.json"]:
                self.assertEqual((project / name).read_text(), "safe" if contained else "PLANTED\n")

    def test_repository_beside_the_project(self):
        def linked(project):
            self.repository(project)
            self.repository(project / "other")
            put(project / "pkg/run")
            (project / "other/.git/hooks").mkdir(exist_ok=True)
            (project / "other/.git/hooks/pre-commit").symlink_to("../../../pkg/run")
        def configured(project):
            self.repository(project)
            self.repository(project / "other")
            put(project / "pkg/hooks/x")
            self.git(project / "other", "config", "core.hooksPath", "../pkg/hooks")
        for script, prepare in [("hook run", linked), ("hook hooks/pre-commit", configured)]:
            with self.subTest(script):
                self.clear()
                self.blocked(script, prepare, [("../other", "commit", "--allow-empty", "-m", "x")], "pkg")

    def test_mktemp_uses_the_private_folder(self):
        project = self.root / "project"
        project.mkdir()
        result = self.session(project, """a=$(mktemp) && [ -f "$a" ] && b=$(mktemp -d) && [ -d "$b" ] || exit 3
            c=$(mktemp -t name) && d=$(mktemp -dt name) && [ -d "$d" ] && e=$(mktemp "$TMPDIR/own.XXXX") || exit 4
            for path in "$a" "$b" "$c" "$d" "$e"; do case $path in "$HOME"/tmp/*) ;; *) exit 5 ;; esac; done
            case $c in */tmp/name.*) ;; *) exit 6 ;; esac
            (echo x > "$HOME/bin/mktemp") 2>/dev/null && exit 7
            (echo x > "$HOME/bin/git") 2>/dev/null && exit 8
            /usr/bin/mktemp 2>/dev/null && exit 9""")
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))


if __name__ == "__main__":
    unittest.main()
