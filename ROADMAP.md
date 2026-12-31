# Roadmap

This file lists the work for the first release and how to prove that each part is done. The product scope
is in [VISION.md](VISION.md). The design and the security rules are in [AGENTS.md](AGENTS.md).

The order shows what depends on what. It is not a set of phases. All parts are in the first release:
macOS on Apple silicon, with Claude Code and Codex.

Mark a part as done only when each check in "Done when" passes on a real Mac.

## Status

| # | Part | Needs | Status |
|---|---|---|---|
| 0 | Workspace, CLI and desktop hello world | - | done, window not tested |
| 1 | Proof that the design works | 0 | not started |
| 2 | Sandbox helper (`srt-host`) | 1 | not started |
| 3 | Daemon | 2 | not started |
| 4 | Contain: run an agent in the sandbox | 2, 3 | not started |
| 5 | Observe: record and control requests | 3, 4 | not started |
| 6 | Scan: MCP, skills, plugins, hooks, transcripts | 3 | not started |
| 7 | Private code detection | 5 | not started |
| 8 | Peer review by a second agent | 4, 6 | not started |
| 9 | Desktop app | 3 to 8 | not started |
| 10 | Release | all | not started |

## 1. Proof that the design works

Small tests, before we write the product. If one fails, change the design in AGENTS.md first.

Done when:

- Claude Code and Codex each sign in and complete a coding task inside srt, with a private home folder.
- A contained process cannot read a planted item in the login Keychain or the data-protection Keychain.
- We know if the proxy can read all HTTPS and WebSocket traffic of both agents. Each gap is written down.
- We know if the macOS DNS leak can be closed. If not, we know how to detect it.
- A 30-minute streaming session works through the proxy without a stall.
- A small Blood daemon runs for 24 hours under load without a crash or growing memory.

## 2. Sandbox helper (`srt-host`)

A small Node program that starts srt and asks the daemon about each request.

Done when:

- It uses exact versions and a lockfile, and it runs from a place that the agent cannot write.
- If the daemon does not answer, or the helper stops, the request is denied and the agent stops.
- No process of a session stays alive after the session ends.

## 3. Daemon

Policy, sessions, events and storage. It listens on a Unix socket.

Done when:

- It starts at login, and restarts after a crash without data loss.
- It refuses a client that runs as another user, and a contained agent cannot connect.
- Policy changes need confirmation in the desktop app.
- The database contains no request bodies, secrets or tokens. A test looks for planted secrets in it.

## 4. Contain

`open-defense run claude` and `open-defense run codex`.

Done when:

- The escape test passes. It tries to read keys, the Keychain and other projects, connect to other hosts,
  change git hooks and agent settings, and open apps.
- If the sandbox cannot start, the agent does not start, and the user sees the reason.
- Containment is optional for each agent. An uncontained agent is clearly marked.

## 5. Observe

Record each request: time, session, destination, method, path, size, decision and coverage.

Done when:

- In a test with a known list of requests, each one appears in the timeline or was blocked by the OS.
- The user can allow, deny or be asked for each host. Changes apply to a running session.
- Traffic that we cannot read is shown as `unknown`, never as safe.
- A request to the model API with a different account or key is reported.
- DNS lookups are shown separately, with their real coverage.

## 6. Scan

Fixed rules, on the device, without starting any scanned program.

Done when:

- It finds MCP servers, skills, plugins, hooks and instruction files for Claude Code and Codex, in the
  home folder and in the project.
- It reads the transcripts of both agents.
- Each rule has one malicious and one safe fixture.
- The scanner process has no network and no write access, and a crash does not stop the daemon.
- It reports when a scanned file changes after the user approved it.

## 7. Private code detection

The user marks private files or folders. The app reports when their content leaves the device.

Done when:

- A copied part of a private file is found in a readable request, also after a change of spaces or JSON
  encoding.
- Traffic to the user's own model provider is shown separately from traffic to other hosts.
- The app stores fingerprints, not a copy of the code.
- We measure false reports on normal coding sessions and write the number here.

## 8. Peer review

Codex reviews Claude Code sessions, and Claude Code reviews Codex sessions. Off by default.

Done when:

- The user sees the exact redacted data before it is sent, and can cancel.
- The reviewer runs contained, without tools, and can reach only its model API.
- It reviews transcripts, skills, MCP settings and hooks, and returns findings with evidence.
- A transcript with a planted instruction does not change policy or make the reviewer run anything.

## 9. Desktop app

Live sessions, request timeline, findings, peer review and settings.

Done when:

- The user can start a contained session, answer a request question and read a finding without the CLI.
- A menu bar item shows if protection is active. It never shows "protected" for an uncontained agent.
- It stays responsive with 100,000 events.
- All main actions work with VoiceOver and with the keyboard.

## 10. Release

Done when:

- The app, CLI, daemon and helper are signed and notarized, and updates are verified before install.
- Install, update and uninstall work on a clean Mac. Uninstall removes the daemon.
- The app contains an escape test that the user can run.
- The README states the limits from VISION.md.
- A person outside the project reviewed the security of the design and the code.

## Later

Not in the first release:

- Linux and Windows
- Cursor CLI, Gemini CLI, Grok CLI and other agents
- Network monitoring of agents outside the sandbox. It needs an Apple system extension
