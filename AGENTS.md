# AGENTS.md

Open Defense protects a developer's code and secrets from their own coding agents. Read
[VISION.md](VISION.md) for the product, its limits and the scope of the first release.

**Experimental build.** See [ROADMAP.md](ROADMAP.md). Only the explicit VoiceOver proof uses synthetic events in the app.
Do not use this build to protect real data.

## How we work

Work on the next part in [ROADMAP.md](ROADMAP.md) that is not done. Update its status in the same change. Never
mark a check as passed if you did not run it. Write what you measured.

A code file has at most 350 lines. Split a longer file by responsibility.
This rule includes tests, shell scripts and workflows. It excludes `.agents/`,
lockfiles, generated files and Markdown. Run `scripts/check-file-size` before a commit.

## Commands

Before you write Blood code, read the skill in `.agents/skills/blood/` (`.claude/skills/blood` links to it).

```sh
export PATH="$HOME/.blood/bin:$PATH"
scripts/check-file-size
scripts/build                  # fetch, check, lint, test and build the three binaries and helper
scripts/build-test             # copy the release to .build/test for the tests; test-core runs it
scripts/test-core              # synthetic sessions and local proxy proofs
scripts/bundle                 # ad-hoc Open Defense.app, no installation
scripts/release --dry-run      # check the archive without an identity or Apple services
.build/open-defense --help
```

Run `blood check --frozen && blood lint --frozen && blood test --frozen` before
each commit. Run `.build/srt-host/node source/packages/protocol/generate.mjs`
after a change to `schema.json`. CI checks that the generated files match.
The build generates a launchd property list in `.build/`. It does not install
or register a login job. See [the proof results](tests/proof/RESULTS.md)
and [the containment and QA checks](tests/escape/README.md).

`workspace.blood` pins the compiler. The skill is a copy of `share/skill` from that toolchain, plus the MIT license file.
Replace it when you change the compiler version. Do not edit it by hand.

## Language

Write all documents, code, comments, commit messages and UI source text in English.

## Terms

| Term | Meaning |
|---|---|
| agent | A coding agent CLI, for example Claude Code or Codex |
| session | One run of one agent |
| contained | The sandbox is active, and connections can leave only through our proxy. DNS and unreadable content are reported separately |
| uncontained | The agent runs normally. We can read its files, but we cannot enforce anything |
| event | One recorded fact, with its source: `enforced`, `observed` or `unknown` |
| finding | A problem reported by a rule or a reviewer, with evidence |
| peer review | A different agent reads a redacted transcript and findings, and returns findings |

## Stack

| Part | Choice | Reason |
|---|---|---|
| Daemon, CLI and desktop app | [Blood](https://github.com/anomalyco/blood) | One language, very few dependencies, and the compiler limits what each package can access |
| macOS system features | Small Objective-C files, where Blood has no API | Menu bar, login item, notifications |
| Sandbox and proxy | srt library in a small Node helper | `filterRequest` and the ask callback exist only in the library |
| Storage | The macOS system SQLite, owned by the daemon | Proven file safety, one writer |

Blood is an owner decision (2026-12-31). It is early pre-alpha, and releases can break our code.
[Switchblade](https://github.com/anomalyco/switchblade) is the reference app: written in Blood, signed,
notarized, and it updates itself.

Rules for Blood:

- **Pin the compiler** with `toolchain` and commit `package.lock`. Upgrade in a separate change, and run
  all tests and the escape test.
- **Set `caps` on each of our packages.** Without it, a local package can access everything.
- **Use first-party packages only** (`source: .Blood`). A package from another author needs a review and a
  written reason here.
- **`allow_ffi` is not a sandbox.** Native code has all the rights of its process. Keep our own C and
  Objective-C files small, and review each one.
- **Use FFI for good open-source Rust, C or C++ libraries** when Blood has no mature equivalent. Prefer
  this to a new implementation of cryptography, parsers or sandbox code. See the next section.
- **Do not trust memory safety alone.** The Blood security policy says that its ownership checker still
  accepts some unsafe programs. Parse hostile files in a separate process with no network and no write
  access.
- **No TLS in Blood code.** The Node helper does all TLS. Never use the `*.Unaudited` packages.

### Native libraries through FFI

- Accept a library only if it is maintained, has a compatible license and has a history of security fixes.
- Call it through a small C ABI. Rust needs an `extern "C"` wrapper crate, and C++ needs an `extern "C"`
  shim. A Rust panic or a C++ exception must not cross the boundary.
- Pin the exact version and its SHA-256 (`Ffi.archives`), or build it from source with a lockfile.
- Put each library in its own Blood package, so that only that package has `ffi`.
- If it reads hostile input, run it in the scanner process, not in the daemon.
- Record the library, version, license and reason in this section when you add it. The daemon links macOS system SQLite through `od_store` (3.54.0 on the proof Mac,
  public domain). Apple supplies the system version. It is used for durable transactions,
  fixed policy and event metadata, and crash recovery. No SQLite archive is bundled.
- [Sparkle 2.11.2](https://github.com/sparkle-project/Sparkle/releases/tag/2.11.2)
  (MIT, bundled license and third-party notices) supplies signed update checks and installation
  through `od_updates`. `scripts/bundle` verifies `Sparkle-2.11.2.tar.xz` against SHA-256
  `5bf1bedbee125ed4de7fa2499969976ba5bd8e2a5bd0c2e3a6ad8757178ac528` before extraction.
  Keep automatic downloads off. Wait for the [session lock](DESKTOP.md#updates) before installation.

Decided against:

- **A fork of Secure Agent:** owner decision (2026-12-31). We build our own app in Blood.
- **Tauri:** owner decision.
- **Go with NSGo:** one GUI codebase, but the library started in October 2026 and its API is not stable.
- **Rust as the main language:** owner decision. The CLI, daemon and desktop app stay in Blood. If a proof
  fails, change the design. Rust libraries are welcome through FFI.
- **Bun for the helper:** the srt README says uploads to a stalled server are buffered without limit
  under Bun, and tells users to use Node for large uploads.
- **Our own sandbox:** too much security code to maintain. If srt fails the escape test and cannot be
  fixed upstream, evaluate [nono](https://github.com/nolabs-ai/nono) (Rust, Apache-2.0) first.

## Processes

```text
Desktop app ─┐
             ├─ Unix socket ─ daemon ─ inherited socket ─ srt-host ─ agent (contained)
CLI ─────────┘                  │                            └─ HTTPS proxy ─ internet
                             SQLite
```

- **daemon:** policy, decisions, storage, scanners, peer review. It starts one `srt-host` per session.
- **scanner:** parses hostile files in its own OS sandbox, without network or write access.
- **srt-host:** starts the sandbox and the proxy, and asks the daemon about each request. It holds no
  policy. Its certificate key stays in memory. The daemon ends all processes of a session when it stops. One per
  session, because srt's `SandboxManager` keeps its state at module level.
- **CLI and app:** clients only. No policy and no direct database access. For an interactive session, the
  client relays a private pseudo-terminal, so the agent never gets the user's own terminal.

Define all messages in one schema. Generate the Blood and TypeScript types from it.

## Layout

```text
source/apps/cli/           od_cli: command line client
source/apps/desktop/       od_desktop: desktop client
source/apps/daemon/        od_daemon: policy, sessions, single writer
source/packages/ipc/       od_ipc: Unix socket client
source/packages/store/     od_store: system SQLite
source/packages/protocol/  od_protocol: shared types, no host access
source/packages/updates/   od_updates: session lock and macOS Sparkle adapter
source/srt-host/           Node helper, exact versions and a lockfile
tests/escape/              synthetic contained programs
tests/proof/               design tests and results
.agents/skills/            skills for coding agents
```

`source/apps/` holds programs. `source/packages/` holds shared libraries. `workspace.blood` finds new
packages in both folders. Package names start with `od_`.

Planned. Create each folder together with its first working code:

```text
source/apps/scanner/       hostile file parsers, run as a separate process
tests/fixtures/            planted skills, hooks, MCP settings and transcripts
```

## Security rules

A change that breaks one of these rules is a bug, even if all tests pass.

1. **Fail closed.** If the daemon, the helper or a decision is missing, deny. Never start an agent
   without the sandbox when the user asked for a contained session.
2. **A contained agent cannot reach its guard.** It must not be able to write our binaries, helper,
   settings or database, read the certificate key, or connect to the daemon socket. The agent must
   not inherit an open file or socket from `srt-host`. An uncontained agent runs as the user and can use the
   CLI and the socket, so a policy change needs confirmation in the desktop app: the daemon checks the code
   signature of the app, and the user confirms with Touch ID or the password.
3. **Deny reads first.** srt allows all reads by default. Deny `/`, then allow the project, the system
   toolchain and the agent's private home. Denying only the user's home leaves other volumes open.
4. **Give each agent a private home for each project.** It holds state and transcripts. Only the weaker login
   stores a credential there. Never expose the user's login Keychain or writable agent settings.
   The home is read-only except for the state names in `writableState`. Never add a settings, hook, skill,
   plugin, MCP or instruction file to that list, and never open the whole home.
5. **Protect files that run later.** In the project, deny writes to every `.git`, and to
   hook, skill, instruction and MCP files. srt protects some of these, but not all. See the next section.
6. **Give a clean environment.** Pass only named variables. Never pass the full host environment.
7. **Never add our certificate to the system trust store.** Give it only to the contained session.
8. **Do not store request bodies, secrets or tokens.** Redact before data reaches the database or a log.
9. **All scanned text is hostile.** Never run it, never follow it, and never start an MCP server to scan
   it. Escape it in the UI.
10. **Peer review needs clear consent.** Redact first and show the data that will be sent. The reviewer
    runs contained in an empty folder with a clean profile, without tools, can reach only its model API, and
    returns data that matches a schema.
    Its findings never change policy.
11. **State what is unknown.** If content or a process cannot be seen, record `unknown`. Never show it
    as safe.

## Git and contained agents

Git outside the sandbox runs programs that a repository's settings name. Do not list dangerous git files.
A list always misses one. A contained agent cannot commit, and the user commits outside. Do not weaken
this rule to make commits work.

- Deny every `.git` by name, at any depth, in the project and in the private home. `extendProfile` denies each
  `HEAD`, but an existing folder with that name, for example `components/Head`, stays writable. A folder is
  a repository for git only if it has one of these. A repository built in the home could be moved.
- `.claude/worktrees/<name>` holds a full checkout, so its files are project files. The protected names in it stay
  denied. `claudeFolder` in `names.mjs` makes this rule.
- APFS ignores letter case and also folds some other letters. `.huſky` opens `.husky`. Seatbelt compares
  bytes. `names.mjs` makes a rule for each spelling.
- One rule covers each path that git or an agent loads: protect every symbolic link on the way, each part that does not
  exist yet, and the final target. A folder includes its contents, and the symbolic links in it are followed in the same
  way. Parent folders of a protected path cannot be moved. `Protection` in `links.mjs` does this. Do not add a second method.
- Do not add one srt rule for each path. The profile then becomes too slow to start. `pathFilters` in `names.mjs` puts
  existing paths into a few patterns. Skip a path that a name rule covers. Above 2,000 paths, `Protection` closes
  the crowded folders as a whole, or no agent starts.
- A protected file can have more hard links. The scan compares file numbers and protects the other names in the
  project. It reads the shorter list of files first, and stops if no file there has a second name. Do not skip
  `node_modules` here: a package manager can link one file into a plugin and into the project.
- The account profile can have 60,000 folders. `accountData` in `git.mjs` lists the folders that an agent writes and
  does not load as settings, with the sources. Never add a name without a source. An unknown name stays in the scan.
- Do not ask the kernel twice for one folder. `Protection` keeps the lists of the project scan. Check the time at each
  link, not only at each folder. Measure a change with `tests/proof/run scan`.
- `git.mjs` gives it the folder and common folder of each repository, `core.hooksPath`, each settings file that git can
  include (also if an `includeIf` is not active now), and the agent files. It starts from the project and from the
  repositories that contain it, and it scans the largest of them. It does not scan a repository that is the account home
  or contains it.
  It also follows symbolic links in `~/.claude`, `~/.codex` and `~/.agents`. It reads names and link targets there, never
  file contents. The account home comes only from the OS, through `account.mjs`. The daemon does not start if
  `OD_ACCOUNT_HOME` is set. Do not add a variable or an argument for it. See Tests for the test form. It runs `git config --list` from `/`, which only parses files. If something cannot be
  read or resolved, no agent starts, and the user sees the reason.
- The scan reads each folder of the project, in parallel. It has 9 seconds. A larger project does not start.
- `clonefile` on a folder copies a `.git` without a check on the names in it. srt has no setting for this.
  `extendProfile` in `sandbox.mjs` adds a deny rule. A program that needs folder clones must copy files.
- Other files that run later stay writable, for example package scripts, a Makefile, CI files, a script that a hook
  calls, a file that an instruction file imports with `@path`, and a filter or monitor program that the user's git
  settings name. The user must read the diff.
- macOS `mktemp` without a template uses a folder that all programs of the user share. Keep it closed. `tools.mjs` puts
  a replacement in the private home. The agent cannot change it.

## The private terminal

The helper leads the session, and the private PTY is its controlling terminal. `allowPty` in srt opens every
terminal of the user, so keep it off. `extendProfile` allows `file-ioctl` on the one device, and the agent can
open `/dev/tty`. It cannot open any terminal by its device name, also not its own. A process that survives the session
therefore cannot reach a later user of the same device number. `extendProfile` checks the exact form of the
srt profile and refuses to start if it differs. Recheck it on each srt upgrade.

A session leader cannot finish its exit while terminal output is unread. The daemon must never wait for it.

## Logins and the Keychain

Never give a contained agent the user's login Keychain. srt 0.0.84 always allows
the Keychain services. It cannot select which items an agent can read. Deny
`~/Library/Keychains` in the account home and the private home. Resolve the
account home through the OS because the helper runs with a different `HOME`.
Test the login and data-protection Keychains separately with disposable markers.
A separate Keychain file per agent still exposes its token and does not cover the
data-protection Keychain.

The preferred design keeps one Keychain item per agent outside the sandbox.
Only the signed daemon can read it. Give the agent a placeholder through
`credentials.envVars` with `mode: "mask"`. Require `tlsTerminate` and one
exact API host in `injectHosts`. The proxy replaces the placeholder only there.
Never inject over plaintext. Never put a credential in argv, a log or SQLite.

- For Claude Code, the owner creates a token with `claude setup-token`.
  Prove the CLI accepts a masked `CLAUDE_CODE_OAUTH_TOKEN`.
- For Codex, check `CODEX_API_KEY` and `OPENAI_API_KEY` separately with `codex exec`.
  Confirm interactive support independently. If ChatGPT needs a refreshable file, use the
  weaker login in the Codex private home.
- The fallback is a fresh, separate login in the agent's own private home.
  Label it **Weaker login** in the UI. The agent can read and send its own token.
  Never import an existing profile. Never share this login between projects. A hostile project could replace the
  login of another one and receive its traffic. The user signs in once for each project until the masked
  Keychain login works.

Only the loopback proof currently supplies a masked value. It generates fake
data. The signed credential store and acceptance by the two CLIs are unverified.
The current clients label the private-home fallback. Do not put a real token in
the test harness.

The first release contains command-line agents only. Keep Open Defense's own
desktop controller outside the sandbox. The srt profile denies WindowServer and
an Electron app's sandbox cannot start inside it.

## Facts about srt

From the [srt README](https://github.com/anthropics/sandbox-runtime) and issues, version 0.0.84,
2026-12-31. srt is a beta research preview. Pin the exact version, and run the escape test after each
srt or macOS update.

- HTTPS content needs `network.tlsTerminate`, which is experimental. `network.filterRequest` then sees
  each request.
- On the pinned version, supply `generateCa()` output as `caCertPem` and `caKeyPem`
  directly to the library. The default ephemeral option writes a private key to disk.
  Recheck this contract on upgrades. The agent receives only the public trust bundle.
- Use the numeric loopback address for the local proxy. Name lookup can fail under the read policy.
- srt 0.0.84 refuses WebSocket upgrades before the request filter. Keep them denied.
  Report the content and account as unknown. Verify HTTPS fallback with each agent.
- Use `network.refuseOpaqueTunnels` where content must be readable. It also stops SSH through the proxy.
- `excludeDomains` is for certificate pinning and mTLS. That traffic is allowed or denied by domain only.
- `srt proxy` has no sandbox. `--control-fd` only updates settings. Neither replaces the library.
- **DNS leak:** on macOS and Windows, a contained process can still resolve names through the system
  resolver. Data can leave inside a name lookup, and our proxy does not see it.
- On macOS, srt uses `sandbox-exec`, which Apple marks as deprecated.
- A sandbox inside a sandbox fails on macOS
  ([issue 67](https://github.com/anthropics/sandbox-runtime/issues/67)). Turn off the agent's own sandbox
  only when ours is confirmed active.
- `allowAppleEvents` lets the agent start apps outside the sandbox. Keep it off.
- `enableWeakerNetworkIsolation` opens a possible leak through `trustd`. Keep it off. Some Go tools will
  then fail to verify certificates.
- The login Keychain is readable by default, and srt has no setting for the Keychain services
  ([issue 755](https://github.com/anthropics/sandbox-runtime/issues/755), open). The explicit file deny
  blocked the planted login marker. The data-protection Keychain remains unverified. The escape
  test must cover both. A missing entitlement is an unknown result. Use a dedicated,
  entitled QA build and an isolated Mac account before trusting real agent logins.
  A missing DNS event is also unknown. Never infer OS denial from a failed lookup.
- Validate the canonical project before launch. A deny below the project cannot protect
  a settings directory chosen as the project itself. Reject protected path components.
  Verify that a public helper file is readable outside and cannot be opened under srt.
  Check this in the preflight and again immediately before executing the agent.

## Session cleanup

Stop the helper's entire process group before reaping its leader. A clean agent
exit does not imply that its children have stopped. Check group disappearance
and each recorded process in synthetic tests. On control loss, the helper must
stop its own group. On helper loss, the daemon must stop that group. A pending
session at startup is interrupted. Keep its exit code unknown.

A group signal cannot prove cleanup of descendants that have left the group.
Darwin marks `NOTE_TRACK` unsupported. Do not use a scan of unrelated process
names or a stored PID after restart to claim that coverage. This check stays
open for release.

## Where agents keep their files

Agents change these paths. Check the current vendor documents before you edit a parser.

| | Claude Code | Codex |
|---|---|---|
| Transcripts | `~/.claude/projects/<project>/<session>.jsonl` | `~/.codex/sessions/` |
| Skills | `~/.claude/skills`, `.claude/skills` | `~/.agents/skills`, `.agents/skills` |
| MCP | `~/.claude.json`, `.mcp.json` | `~/.codex/config.toml`, `.codex/config.toml` |
| Hooks | `settings.json` in `~/.claude` or `.claude` | `hooks.json` or `config.toml` in `~/.codex` or `.codex` |

## Prove these first

See [measured results](tests/proof/RESULTS.md) for the current evidence.

1. Claude Code and Codex can sign in and work while contained, with a private home and without the login
   Keychain. Prove this before all other work.
2. Both accept our certificate for all traffic. An open report says that Codex WebSocket traffic does not
   ([issue 46489](https://github.com/openai/codex/issues/46489)).
3. The DNS leak can be closed or detected (see the srt facts).
4. Long streaming answers work through the proxy without stalls.
5. A Blood daemon runs for 24 hours under load without a crash or growing memory.
6. The desktop app works with VoiceOver. Open Blood issues report gaps in virtual lists
   ([issue 8732](https://github.com/anomalyco/blood/issues/8732)) and text fields
   ([issue 13635](https://github.com/anomalyco/blood/issues/13635)).

## Tests

- Each security rule needs a test that tries to break it.
- `scripts/build` makes only the release. `scripts/test-core` runs `scripts/build-test`, which copies the release to
  `.build/test` and replaces one file, `srt-host/account.mjs`. The test form takes `HOME` as the account home and refuses
  the home of a real user. `test_release.py` checks that nothing else differs. Never ship `.build/test`.
- Never start a session with the release or an old build in a test. It scans the real `~/.claude`, `~/.codex` and `~/.agents`.
- Test that denied actions fail. Do not test only that allowed actions work.
- Each scanner rule needs one malicious fixture and one safe fixture.
- Fixtures use fake secrets only. Never commit a real transcript, key or private path.
