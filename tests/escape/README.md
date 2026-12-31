# Containment checks

Use Apple silicon and the pinned compiler. Run from the repository root.

```sh
scripts/check-file-size
scripts/build
scripts/test-core
```

The tests use disposable state directories, native stand-ins and generated
values. They do not sign in, run installed agents, register a login job,
launch a window or change system trust. The DNS test uses only the fixed
example name. For the measured limits, see [the proof results](../proof/RESULTS.md).

| Check | Evidence and limit |
|---|---|
| Files and descriptors | `agent.c` writes to the project and private state folders, checks that its three standard descriptors are a terminal (`isatty` only) and enumerates `/dev/fd`. It expects permission errors for synthetic keys, the other profile, the guard, the daemon socket and protected project files. |
| Terminal | `terminal.c` and `test_terminal.py` drive a session from a terminal that the test owns: raw mode on and off, `/dev/tty`, Ctrl-C, resize and `stty`. Opening a second PTY of the test for read or write fails. The ioctl check on that PTY and on every `/dev/ttysNNN` asks the kernel through `sandbox_check`. No descriptor for the second PTY is available to the agent, so no real ioctl is sent. A stopped client must not block the daemon. |
| Git | `test_git.py` runs each attack twice. Without the sandbox, git must start the marker program. After the contained run, git outside must not start it. Cases: common folder pointer, linked worktrees, submodule settings and hooks, renamed, linked, cloned, swapped and moved repositories, bare repositories, worktree settings, `.husky`, `core.hooksPath`, included settings, hard links and other spellings. The hard link and swap cases were already refused before the fix. |
| Symbolic links | `test_links.py` starts with working symbolic links from git or agent files into the project. Cases: one hook, a hooks folder, a chain, a missing target, `..` after a link, `.husky`, `core.hooksPath`, a submodule, a nested repository, a project in a subfolder, an `includeIf` that is not active yet, renamed parent folders, and agent settings, skills, rules and instructions. The controls run the marker or read the planted text. Loops through folders are followed once. A symbolic link that cannot be resolved stops the start with a reason. |
| Many links, hard links and nearby folders | `test_shapes.py`: 500 and 1,500 symbolic links in a skill or a worktree, 500 separate targets, a crowded folder, and too many targets, which stop with a reason. Files in `.claude/worktrees` are writable and the settings inside are not. Hard links of hooks and agent settings are protected, and hard links between packages stay writable. Symbolic links from the rest of the repository into a project in a subfolder are covered. `mktemp` uses the session folder. |
| Account profile | `tests/host/account.test.mjs` uses a synthetic account home with symbolic links from `.claude`, `.codex` and `.agents` into the project. Folders with session data are skipped, and unknown names are not. The test form of the helper refuses the home of a real user. |
| Release form | `test_release.py`: the daemon refuses `OD_ACCOUNT_HOME`, also if it is empty. The release takes the account home only from the OS. The test form differs in one file. The generated profile of the test form still denies the Keychain folder of the real account. No test starts a session with the release. |
| Not covered | Files imported with `@path`, scripts that a hook calls, programs that git settings name, symbolic links from other places in the account home, and a deleted database, which returns to the default policy. |
| Private home | `test_home.py` plants each type of settings, hook, skill, plugin, MCP and instruction file in project A. A session in project B, and the other agent, must not see or open them. A fake login of project A, also with a date in the future, must not reach project B. Real agents may need a settings file that is now read-only. This is unverified. |
| Request bursts | 200 parallel requests to unapproved hosts each get a refusal and a stored fact, and the session continues. A unit test covers the limit of 1,024 waiting requests. |
| First start | `store/crash.c` stops the real store code with SIGKILL at four points of the first start. The daemon must then start. A database that is empty, truncated, damaged or without the right version is refused with a reason and kept unchanged. A leftover of a first start cannot replace a stored policy. |
| Network | A direct connection to a listening loopback port fails. A request for an unapproved destination produces a denied connection fact. Local HTTPS and masked credentials have separate positive controls. DNS coverage remains unknown. |
| Environment | Fake values in the daemon environment must be absent from both agents, SQLite and the daemon logs. The approved mask proof uses its own generated values and local service. |
| Concurrent sessions | Disconnect the Claude stand-in while the Codex stand-in is reading the private terminal. The other task must still complete and have its own exit record. |
| Exit | `test_contain.py` checks the helper, agent and child PIDs and their group after normal exit and abrupt loss of each of the client, helper and daemon. Descendants outside this process group remain unverified. |
| Recovery | After a daemon crash, the prior interrupted session has an end time and an unknown exit code. Committed decisions survive restart. A marker in a request, command or error is absent from the database and logs. |
| Approval | A same-user client can propose. A client-supplied role gives no authority. Blood tests cover a changed, repeated, expired or superseded confirmation. Signed acceptance needs a QA Mac. |

## Needs QA Mac

Use a disposable login without personal data. Record the build revision,
OS, hardware, control result and test result. Never record credentials or
request data. Keep each unavailable check unknown.

- **Application launch.** Start with TextEdit closed. Run `/usr/bin/open -b com.apple.TextEdit`
  outside containment. Confirm it opens, then quit it. Run
  `tests/proof/run open-app --qa-mac` and confirm that TextEdit stays closed.
  Repeat the outside control, then quit TextEdit. A successful inside request
  or a window appearing is a failure. A timeout, a missing outside control
  or an unsuccessful preflight is unknown. This command is excluded from CI.
- **Keychain.** Use the [marker procedure](../proof/keychain/README.md) with a
  signed fixture entitled for a dedicated test group. Require working controls
  for both Keychains and cleanup of every marker.
- **Signed approval.** Use the hardened Developer ID build of the daemon and
  the desktop app from the same team. The desktop identifier must be
  `org.open-defense.desktop`. Run `.build/open-defense propose codex offline`,
  then `.build/open-defense-desktop --review`. Check the exact agent, policy
  and login warning. Cancel and confirm no change. Propose again, authenticate
  with Touch ID or the password, and check that exactly one revision is applied.
  A second review must fail. Repeat with a changed proposal while the old
  dialog is visible. The old dialog must not approve the replacement.
- **Login and restart.** The build only generates `.build/org.open-defense.daemon.plist`.
  On an isolated QA installation, check that login starts one daemon. Check
  `.build/open-defense status`, terminate that test daemon unexpectedly and
  verify that launchd restarts it with prior committed facts intact. A second
  local user must fail to connect. The automated UID comparison and restart
  tests do not exercise a second macOS account or launchd.
- **Accessibility.** Follow the [VoiceOver check](../proof/voiceover.md).
- **Real agents.** The [owner command](../proof/RESULTS.md#owner-check)
  requires separate manual sign-in and a fixed coding task. Do not reuse any
  existing profile or credential.
