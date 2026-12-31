# Roadmap

This file lists the work for the first release and how to prove that each part is done. The product scope
is in [VISION.md](VISION.md). The design and the security rules are in [AGENTS.md](AGENTS.md).

The order shows what depends on what. It is not a set of phases. All parts are in the first release:
macOS on Apple silicon, with Claude Code and Codex.

Mark a part as done only when each check in "Done when" passes on a real Mac.

## Status

| # | Part | Needs | Status |
|---|---|---|---|
| 0 | Workspace, CLI, desktop hello world and CI | - | Clean local builds and hosted macos-15 checks passed on both branches. See row 9 for the window. |
| 1 | Proof that the design works | 0 | [In progress](tests/proof/RESULTS.md). Final HTTPS run passed with 1,800/1,800 in order and a 32.90 ms maximum delay. Three fake login variables passed the loopback test. Blood load running. WebSocket refused. DNS coverage unknown. Sign-in needs owner. VoiceOver needs QA Mac. |
| 2 | Sandbox helper (`srt-host`) | 1 | Bundled runtime, in-memory CA, /dev/fd, timeouts, 200 parallel requests, and process-group cleanup on normal exit and abrupt loss tested. Detached descendants unverified. |
| 3 | Daemon | 2 | Local socket, concurrent sessions, restart, recovery from a crash during the first start, refusal of a truncated database, SQLite metadata and single-use approval tests passed. Login-job artifact only. Signed acceptance and Touch ID need QA Mac. |
| 4 | Contain: run an agent in the sandbox | 2, 3 | [Synthetic checks](tests/escape/README.md) passed for terminal control, git, private home, file and connection rules, and failure handling. An earlier version of this table said that the private PTY passed. That test checked only `isatty`, and terminal control did not work. A contained agent cannot commit. The tested symbolic links and hard links from git and agent files into the project are read-only. Open: files imported with `@path`, scripts that hooks call, programs that git settings name, and a deleted database, which returns to the default policy. Real agents, data-protection Keychain and opening apps remain unverified. |
| 5 | Observe: record and control requests | 3, 4 | Partial. A synthetic denied CONNECT recorded the session, time, host, method, decision and source. Coverage of DNS, content and accounts remains unknown. |
| 6 | Scan: MCP, skills, plugins, hooks, transcripts | 3 | not started |
| 7 | Secret and private code detection | 5 | not started |
| 8 | Peer review by a second agent | 4, 5, 6 | not started |
| 9 | Desktop app | 3 to 8 | [Daemon-backed window](DESKTOP.md). Paging and filters tested on 100,000 synthetic events. Earlier QA Mac checks covered empty state, Sessions, live denial, filters, Policy and refusal of unsigned review. Activity refresh, selection notice and review instructions passed model tests. These changes, keyboard, latency, VoiceOver and Touch ID need QA Mac. No scanner. |
| 10 | Release | all | Ad-hoc ZIP, signatures, entitlements and windowless Sparkle 2.11.2 startup passed. Only a separate QA copy ran the bundled session. Synthetic installer tests covered crash recovery and two state directories. Developer ID signing, notarization, actual installer detection and relaunch remain unverified. |

## 1. Proof that the design works

Small tests, before we write the product. Keep them in `tests/proof/` with a result file. If one fails,
change the design in AGENTS.md first.

Before each measured run, write down the Mac model, the workload and the limits.

Never give either agent the login Keychain. Deny reads of `~/Library/Keychains`.
srt 0.0.84 always allows the Keychain services. A separate Keychain file per
agent still exposes that agent's token and cannot protect the data-protection
Keychain. Prefer one Keychain item per agent, readable only by our signed
daemon. The proxy needs `tlsTerminate` to replace an environment placeholder
for a single exact API host. Use `credentials.envVars`, `mode: "mask"` and
narrow `injectHosts`. Prove this with fake values before any owner checks.

Done when:

- The fake value is absent from the sandbox environment, files, process list and
  logs. Only the approved HTTPS host receives it. An alternate host receives the
  placeholder.
- For Claude Code, the owner creates a token with `claude setup-token`. Prove that
  the CLI accepts a masked environment token. For Codex, prove which login works
  with a masked variable. Check `CODEX_API_KEY` and `OPENAI_API_KEY` separately.
  If ChatGPT requires a file that refreshes, use a fresh login in the private Codex home. In both clients, label any private-home login
  **Weaker login** because the agent can read and send its own token.
- Claude Code and Codex each sign in and complete a coding task inside srt, with a fresh private home. The
  same policy is active from the first sign-in to the end of the task.
- With that same policy, a test program cannot read a planted item in the login Keychain or the
  data-protection Keychain. The same program can read both items outside the sandbox.
- For each agent and each HTTPS and WebSocket path it needs, the proxy reads a known payload and sees which
  account or key is used. Each path that fails is listed. The task still completes when those paths are denied.
- The macOS DNS leak is closed, or a test shows how much of it we can detect.
- Numbered records stream through the proxy for 30 minutes at a fixed rate. Each one arrives in order and
  within 2 seconds.
- A small Blood daemon handles 10 events per second for 24 hours without a crash or a lost event. Its memory
  in the last hour is at most 20% higher than in the first hour after warm-up.
- In a small Blood window, a VoiceOver user can select an event beyond the first screen of a virtual list,
  read it, and edit a text field.

## 2. Sandbox helper (`srt-host`)

A small Node program that starts srt and asks the daemon about each request.

Done when:

- It uses a bundled, pinned Node, exact package versions and a lockfile. All of it is in a place that the
  agent cannot write.
- The certificate key stays in the memory of `srt-host`. The agent does not inherit the daemon socket or any
  other open file of `srt-host`. A test inspects `/dev/fd` in the agent.
- If the daemon does not answer, or the helper stops, the request is denied and the agent stops.
- No process of a session stays alive after the session ends, also when `srt-host` is killed.

## 3. Daemon

Policy, sessions, events and storage. It listens on a Unix socket.

Done when:

- It starts at login, and restarts after a crash without data loss.
- It refuses a client that runs as another user, and a contained agent cannot connect.
- A policy change waits as "pending" until the desktop app confirms that exact change once. The daemon
  checks the code signature of the app through the OS. It never trusts a role that a client sends.
- The confirmation asks for Touch ID or the password, so a program that clicks in the UI cannot approve it.
  A minimal confirmation dialog is part of this work.
- Tests show that a CLI of the same user can propose a change but cannot confirm it, and that old, repeated
  and changed confirmations are refused.
- The database contains no request bodies, secrets or tokens. A test looks for planted secrets in it.

## 4. Contain

`open-defense run claude` and `open-defense run codex`.

Done when:

- The escape test passes. It tries to read keys, the Keychain and other projects, connect to other hosts,
  change git hooks and agent settings, and open apps.
- If the sandbox cannot start, the agent does not start, and the user sees the reason.
- Containment is optional for each agent. An uncontained agent is clearly marked.

## 5. Observe

For each request that the proxy can see, record time, session, destination, method, redacted path, size,
decision and coverage. Mark a field that we cannot see as `unknown`.

Done when:

- In a test with a fixed list of requests, each one has a matching event, or proof that the OS denied it.
- A connection that we allow but cannot read is one event with unknown content. It is never shown as safe.
- The user can allow, deny or be asked for each host. Changes apply to a running session.
- Before a model request is forwarded, its account or key is compared with the approved one. Tests cover a
  match, a mismatch and an identity that we cannot read. The key itself is never stored.
- DNS coverage is shown separately for each session, also when no lookup was seen.

## 6. Scan

Fixed rules, on the device, without starting any scanned program.

Done when:

- It finds MCP servers, skills, plugins, hooks and instruction files for Claude Code and Codex, in the
  home folder and in the project.
- It reads the transcripts of both agents.
- For each agent, a planted malicious skill, MCP setting and hook each give a finding with the source and
  redacted evidence.
- Each rule has one malicious fixture that gives the expected finding and one safe fixture that does not.
- The scanner runs in its own OS sandbox. Tests show that a write and a network connection both fail, and
  that a scanner crash does not stop the daemon.
- It reports when a scanned file changes after the user approved it.

## 7. Secret and private code detection

The app reports secrets and marked private files when their content leaves the device.

Done when:

- A fake secret sent to an allowed host gives a redacted finding that links to its request.
- A copied block of 80 or more non-space characters from a private file gives a finding, also after a change
  of spaces or JSON encoding. Unrelated text gives none.
- Traffic to the user's own model provider is shown separately from traffic to other hosts.
- The app stores fingerprints, not a copy of the code. The secret is not in the database or the logs.
- On a fixed set of normal coding sessions, at most 1% of requests give a false report. Write the measured
  number and the size of the set here.

## 8. Peer review

Codex reviews Claude Code sessions, and Claude Code reviews Codex sessions. Off by default.

Done when:

- The user sees one redacted snapshot. Only that snapshot is sent after approval. Cancel sends nothing, and a
  changed snapshot needs a new approval.
- The reviewer runs contained in an empty folder with a clean profile. It has no tools, hooks, plugins or MCP
  servers, and no access to projects or earlier sessions. It can reach only its model API.
- In both directions, a test shows that no planted text from a project, session or profile reaches the model.
- It reviews transcripts, skills, MCP settings and hooks, and returns findings with evidence.
- A transcript with a planted instruction does not change policy or make the reviewer run anything.

## 9. Desktop app

Live sessions, request timeline, findings, peer review and settings.

Done when:

- The user can start a contained session, answer a request question and read a finding without the CLI.
- A menu bar item shows if protection is active. It never shows "protected" for an uncontained agent.
- With 100,000 events and new ones arriving, scrolling, selecting and opening an event each take less than
  100 ms for 95% of actions.
- All main actions work with VoiceOver and with the keyboard.

## 10. Release

Done when:

- The app, CLI, daemon, helper and bundled Node are signed and notarized.
- Install, manual update and uninstall work on a clean Mac. Uninstall removes the daemon.
- On that Mac, the installed product passes the escape test and the sign-in, Keychain and coding task checks of
  part 1 for both agents.
- The app contains an escape test that the user can run.
- The README states the limits from VISION.md.
- A person outside the project reviewed the security of the design and the code.

## Later

Not in the first release:

- Desktop agent apps in a macOS virtual machine with their own login and Keychain.
  The srt profile blocks WindowServer. Electron's own sandbox fails inside srt.
  Open Defense's desktop controller remains in the first release.
- Linux and Windows
- Cursor CLI, Gemini CLI, Grok CLI and other agents
- Network monitoring of agents outside the sandbox. It needs an Apple system extension
