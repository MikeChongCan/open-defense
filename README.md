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
- If a git hook, a git settings file or an agent settings file is a link into the project, its target is read-only
  too. The session does not start if such a link cannot be resolved or leads to the whole project.
- Other files that an instruction file imports, for example with `@docs/rules.md`, stay writable. The same is true for
  programs that a hook starts.
- Agent settings, hooks, skills, plugins and MCP servers in the private home are read-only. Each project has its
  own private home and its own login, so you sign in once for each project. The real agents are not yet tested
  with this.

[VISION.md](VISION.md#honest-limits) lists the limits of the design.

## License

Licensed under either the [Apache License 2.0](LICENSE-APACHE) or the [MIT license](LICENSE-MIT), at your option.

Unless you state otherwise, any contribution that you submit for inclusion in this project is licensed under
both licenses, without additional terms.
