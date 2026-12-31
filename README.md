# Open Defense

Protect your code and secrets from your own coding agents. A macOS desktop app, CLI and background daemon,
written in [Blood](https://github.com/anomalyco/blood).

**Status: early development. Do not rely on it for protection yet.**

- [VISION.md](VISION.md): what it does, and its limits
- [ROADMAP.md](ROADMAP.md): what is done and what is next
- [AGENTS.md](AGENTS.md): design, security rules and build commands

## Limits of this build

- **Known escape: git hooks that are symbolic links.** If a hook or a hooks folder links to a file in the project,
  the agent can change that file, and git runs it outside the sandbox on your next commit. Settings and skills
  that are links have the same problem. A fix is in progress.
- **The login file is shared between projects.** A hostile project can replace the login that your other projects use.
- **A contained agent cannot commit.** Each `.git` file or folder in the project is read-only for it, and it
  cannot create a repository. Read the diff, then commit outside the sandbox.
- **Read the diff before you run anything.** The agent can still change files that run later, for example
  package scripts, a Makefile, CI files, and programs that your git settings name.
- A contained agent cannot create a file or folder with the name `HEAD`, in any letter case, because git treats
  a folder with that file as a repository. It also cannot clone a whole folder with `clonefile`.
- Agent settings, hooks, skills, plugins and MCP servers in the private home are read-only. Each project has its
  own private home. Only the login file is copied between projects. The real agents are not yet tested with this.

[VISION.md](VISION.md#honest-limits) lists the limits of the design.

## License

Licensed under either the [Apache License 2.0](LICENSE-APACHE) or the [MIT license](LICENSE-MIT), at your option.

Unless you state otherwise, any contribution that you submit for inclusion in this project is licensed under
both licenses, without additional terms.
