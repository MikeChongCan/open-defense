# Open Defense

Protect your code and secrets from your own coding agents. A macOS desktop app, CLI and background daemon,
written in [Blood](https://github.com/anomalyco/blood).

**Status: early development. Do not rely on it for protection yet.**

- [VISION.md](VISION.md): what it does, and its limits
- [ROADMAP.md](ROADMAP.md): what is done and what is next
- [AGENTS.md](AGENTS.md): design, security rules and build commands
- [Desktop](DESKTOP.md) covers the app, daemon controls, keyboard shortcuts and update feed.

## Limits of this build

- **A contained agent cannot commit.** Each `.git` file or folder in the project is read-only for it, and it
  cannot create a repository. Read the diff, then commit outside the sandbox.
- **Read the diff before you run anything.** The agent can still change files that run later, for example
  package scripts, a Makefile, CI files, and programs that your git settings name.
- A contained agent cannot create a file or folder with the name `HEAD`, in any letter case, because git treats
  a folder with that file as a repository. An existing folder with that name stays writable. The agent also
  cannot clone a whole folder with `clonefile`.
- A contained agent cannot create, change or remove a file or folder with a protected name, for example `CLAUDE.md`,
  `AGENTS.md`, `.claude` or `.husky`. This includes installed packages. A clean reinstall of a package that contains
  `CLAUDE.md` fails. Do it outside the sandbox.
- If a git hook, a git settings file or an agent settings file is a symbolic link into the project, its target is
  read-only too. Its hard links in the project are also read-only. This includes symbolic links in `~/.claude`, `~/.codex`
  and `~/.agents`, and in the repository that contains the project. The session does not start if such a symbolic link
  cannot be resolved, leads to the whole project, or if there are too many different targets.
- A worktree in `.claude/worktrees` is writable. Its `.git`, `.claude` and other protected names are not. The agent
  cannot create a worktree, because `.git` is read-only.
- `mktemp` uses a temporary folder of the session. `/usr/bin/mktemp` without a template, and other programs that use only
  the shared macOS temporary folder, fail.
- **These files stay writable and can run or steer an agent later:** files that an instruction file imports, for example
  with `@docs/rules.md`, scripts that a hook calls, and programs that git settings name.
- Symbolic links from other places in your home, for example shell files or another agent settings folder, are not checked.
- If the database of Open Defense is deleted, the next start creates a new one with the default policy. You get no warning.
- `OD_STATE` selects the folder of the daemon's database. A daemon with another folder has its own policy. This is not a
  protection against programs outside the sandbox: a program that runs as you can start its own daemon.
- The auto memory of Claude Code in `~/.claude/projects` is not checked for symbolic links into the project.
- Agent settings, hooks, skills, plugins and MCP servers in the private home are read-only. Each project has its
  own private home and its own login, so you sign in once for each project. The real agents are not yet tested
  with this.

[VISION.md](VISION.md#honest-limits) lists the limits of the design.

## License

Licensed under either the [Apache License 2.0](LICENSE-APACHE) or the [MIT license](LICENSE-MIT), at your option.

Unless you state otherwise, any contribution that you submit for inclusion in this project is licensed under
both licenses, without additional terms.
