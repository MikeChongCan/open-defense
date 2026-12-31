# Design proofs

Open Defense is experimental. See [the owner check](#owner-check) for live
agent sign-in and [the QA checklist](../escape/README.md) for checks that
require a disposable Mac login.

## Setup and limits

On 2026-12-31 the local runs used a Mac17,6 with Apple M5 Max, 128 GiB,
macOS 27.3 (26C62), arm64, Blood 0.0.28, Node 24.24.0 and srt 0.0.84.
The automated tests used synthetic data, clean environments and new
directories. No active agent profile, real credential, system proxy change
or trust store change was used.

| Check | Limit | Result |
|---|---|---|
| Loopback HTTPS | 1 record/s for 30 minutes, all 1,800 in order, no delay over 2,000 ms | Passed. Final maximum delay 32.90 ms |
| Fake logins | Only the allowed TLS host receives the value. No marker in sandbox checks. | Passed for three variables using stand-ins |
| Agent sign-in and coding | Both real CLIs complete the task under the sign-in policy | **Needs owner** |
| Login Keychain | Outside reads succeed on both sides of an unsuccessful sandbox read | Planted marker hidden and removed |
| Data-protection Keychain | Same controls as the login Keychain | **Unknown.** Setup requires an entitlement |
| DNS | Compare the same five lookups inside and outside with the callbacks | 5/5 resolved outside, 0/5 inside, 0 callbacks. **Unknown** coverage |
| WebSocket | Observe a known payload and account or demonstrate real fallback | Upgrade refused before filtering. Real fallback **needs owner** |
| Blood receiver | 10 events/s for 24 measured hours after warm-up, zero losses, at most 20% RSS growth | **Running** |
| Window, VoiceOver and authentication | Select and read an off-screen item, edit a field, confirm an exact change with Touch ID or password | Desktop built. **Needs QA Mac** |

## Stream and proxy

After `scripts/build`, run `tests/proof/run stream short`, `tests/proof/run stream ws`
and `tests/proof/run stream full`. The last command takes 30 minutes. Each long
run measures delay against the fixed send schedule, checks the count and order,
and requires a clean exit. The filter matched the synthetic body and account
header and the HTTPS origin received the body. Each complete stream had one
connection callback and one request callback.

| UTC | Profile | Records | Largest delay | Status |
|---|---|---|---|---|
| 13:21:45–13:51:46 | Numeric proxy address | 1,800 | 49.31 ms | Passed |
| 14:02:32–14:32:33 | Startup read check | 1,800 | 4.38 ms | Passed |
| 14:13:57–14:43:57 | Explicit Keychain denies | 1,800 | 3.17 ms | Excluded due to shell error |
| 14:44:39–15:14:40 | Explicit Keychain denies and fresh configuration directories | 1,800 | 32.90 ms | Passed |

The launcher changed during the third run. Bash reported a parse error after
the stream ended. The temporary directory was removed. The repeat used a
fixed copy of the launcher from `f5fdeee` with the same workload and bounds.

- The first short test failed with `ENOTFOUND` resolving the proxy address.
  Changing the proxy address to `127.0.0.1` yielded 5/5 ordered records.
- The default srt CA option writes a private key. The helper passes an
  in-memory pair and the tests verify an empty key path, a public trust
  bundle and no private key material in the proxy temporary directory.
- The synthetic TLS WebSocket upgrade ended with `ECONNRESET` after one
  connection callback, zero requests at the filter and zero origin upgrades.
  Keep upgrades denied. Real account and WebSocket coverage are unknown.
- The first `example.com` lookup failed inside srt without a callback.
  `tests/proof/run dns` repeated the same fixed name five times on each side.
  The proxy saw none of the five sandbox attempts. No packet capture was
  used. Failure to resolve does not prove that the OS blocked DNS.

## Fixes after the security review

On 2026-12-31 an independent review found five defects. The new session tests also ran against the earlier build.
They failed there and pass with the fix, except four that passed on both: a hard link to git settings, two
refusals of a damaged or unversioned database, and a stopped client that must not block the daemon.
Earlier versions of the roadmap and the QA checklist said that the private PTY passed. That check was only `isatty`.

| Defect | Before | After |
|---|---|---|
| Git settings and pointers in the project | Git outside ran the agent's marker program in 16 of 17 tests | 0 of 17. Each control without a sandbox ran it |
| Terminal control | `tcsetattr` and `stty` failed, `/dev/tty` did not open, Ctrl-C did not end the agent | Raw mode, `/dev/tty`, Ctrl-C and resize work. A second PTY of the test stays closed |
| 200 parallel requests | The session ended with code 125 and no reason | 200 refusals, 200 stored facts, exit 0 |
| Private home | Project A could write settings files in a home that all projects shared | Settings cannot be written. Project B sees nothing of project A |
| Crash in the first start | Each later start failed | The daemon starts after SIGKILL at four points |

These results cover only the cases in the tests. A second review on the same day found gaps in these fixes. The new tests
ran against that earlier build first. Those for the gaps failed there and pass now.

| Gap in the first fixes | Before | After |
|---|---|---|
| Symbolic link from a git hook, hooks folder or settings file into the project | Git outside ran the marker in all 9 tests of this type | 0 of 9. Each control ran it |
| Symbolic link from an agent file with another name | The planted text was readable in 5 of 9 link types, and from a folder above the project | 0 of 9 |
| Shared login file | A login of project B was present in project A | Each project has only its own login |
| `AGENTS.override.md` and plugin folders in the project | Writable | Not writable |
| Project path with `file-clone` | No start | Starts. A folder named `Head` stays writable |
| 100,000 folders | 10.8 s in the review | 2.7 s and 2.8 s for the complete start, with a load average above 100 |
| Database truncated to zero bytes | The daemon started with the default policy | Refused with a reason, file unchanged |

1,000 nested repositories started in 2.2 s and 1.9 s. The file names for Claude Code and Codex come from their public
documents and source on 2026-12-31. The real agents were not run.

A third review on the same day confirmed these fixes and found more shapes. The new tests ran against the earlier build first.

| Gap | Before | After |
|---|---|---|
| 500 symbolic links in a skill, 1,500 in a worktree | "Sandbox startup failed" | Starts |
| Hard links of git hooks, `.husky` hooks and `.claude/settings.json` | Git outside ran the marker in 3 of 3 hook tests, and the planted settings were readable | 0 of 3, and not readable |
| Project in `repo/pkg`, symbolic links from `repo/other` | Marker ran for the nested repository, planted settings were readable | Closed |
| Symbolic links from a synthetic `~/.claude`, `~/.codex` and `~/.agents` | 7 of 7 tests failed | 7 of 7 pass |
| `mktemp` without a template | Failed | Uses the session folder |

Two of the new tests, 500 separate targets and one crowded folder, did not run on the earlier build.
A project with 20,000 folders and 160,000 files, with one hard link of `CLAUDE.md`, started in 4.5 s and 3.5 s with a load
average of about 115. One `sandbox-exec` start with 1,500 separate path rules took 67 s. The same paths as patterns took 0.39 s.

The test variable for the account home was then removed from the release. The daemon refuses to start with it. Tests use a
copy of the release with one other file. No test starts a session with the release, so the rules for links in a real
account home are not proven. One early test run used an old helper by mistake and scanned the folder names and link targets of the real
profiles. Each scan stopped at the 9 second limit on a busy Mac. The next section has the fix. The two tests with 1,500 and 2,100 links passed
earlier the same day, but then also reached this limit in the last full run and in two repeats, at load averages from 95 to 170.

### Scan time

`tests/proof/run scan` makes synthetic folders with the counts of a large real profile: 64,296 folders and 646 symbolic links.
Times are for the scan only, at least three runs each, on the same Mac with load averages from 105 to 290 before and from 40 to 170 after.

| Case | Before | After |
|---|---|---|
| 2,100 symbolic links to one folder | 21.9 to 23.7 s | 0.1 to 0.8 s |
| 2,001 separate targets (refused) | 12.1 to 18.3 s | 0.1 to 0.9 s |
| Large profile | 104 s, 106 s, and stopped at 120 s | 0.6 s at a load of about 50, 1.6 to 4.6 s at about 100 |

Most of the time after the change is kernel time to read about 45,000 folders. While all test files ran in parallel, the large
profile took 6.2 to 10.5 s, so a very busy Mac can still reach the 9 second limit. The session then does not start, and
the user sees the reason.

The owner then allowed one measurement of the real profile with an empty project. It took 3.9 s for 22,970 folders and 406 links.
Only counts were printed. It was not measured with a large project.

The same slow scan caused a wrong message. The time limit was not checked between the links of one folder, so the daemon stopped
the helper after 15 seconds and reported "Check srt". A helper that is stopped for this reason now has its own message.

Still open: files that an instruction file imports with `@path`, scripts that a hook calls (a test script of the review
ran one), programs that git settings name, symbolic links from other places in the account home, and a deleted database,
which returns to the default policy.

Two more facts came from this work:

- `clonefile` on a folder copied `.git` to a name with writable settings, also with every `.git` denied by name.
  The helper now adds a rule against folder clones to the srt profile.
- With a controlling terminal, the exit of the helper waits for unread terminal output. An intermediate version of this fix stopped
  answering while a client was stopped. The daemon now collects the helper later and answers other clients.

Not measured: real agents with the read-only settings, vendor names for state files, and tools that need folder clones.

## Keychain and file checks

Run the [Keychain fixture](keychain/README.md) with only its own disposable
markers. For each store require a successful read before and after the sandbox
probe. Missing setup or cleanup leaves the proof incomplete.

The login reads succeeded outside before and after, and the inside read
returned -25300. Cleanup succeeded. The data-protection add returned
[-34018, missing entitlement](https://developer.apple.com/documentation/security/errsecmissingentitlement).
No second item was created. The combined check exited 2. Repeating with the
startup check and then both explicit Keychain denies gave the same results.
An entitled QA build is required to check the data-protection Keychain.

The private-home fixture could read the planted file before the explicit
deny. With the deny, reads and writes failed for both agents. Each agent
could still write ordinary private files and could not read the other
profile's marker. A project named `.codex` initially started. The revised
policy refused all six protected roots and still admitted an ordinary project.

## Blood receiver

The [driver and reproduction commands](soak/README.md) cover a bounded
256-event Blood receiver. This test does not measure the product daemon's
SQLite writer. The quick run acknowledged 500/500 events. The receiver
rejected a sequence gap and an oversized line.

The real run started at 13:18:04 UTC. Five warm-up minutes precede 864,000
measured acknowledgments. The first measured hour had 60 RSS samples with
a mean of 1,833.6 KiB. The last-hour mean must be at most 2,200.32 KiB.
Check the count, timing, exit code and both RSS windows. Only a real
`status: pass` in the final file counts.

```sh
tail -2 .scratch/soak-proof/real/rss.csv
# The result file appears after the driver stops.
cat .scratch/soak-proof/real/result.json
```

See the [VoiceOver procedure](voiceover.md) for the unrun window check.

## Masked login proof

After building, run `tests/proof/run login claude`, `tests/proof/run login codex`
and `tests/proof/run login codex-openai`. Each uses a stand-in and a new fake value. It checks the wrapper
and the waiting child's command line, the child's environment and arguments,
project and temporary files, a simulated client cache, stdout and stderr.
No other process is inspected.

| Candidate variable | HTTPS localhost | HTTPS 127.0.0.1 on the same port | Marker in the sandbox checks |
|---|---|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` | Test value | Same placeholder as the client | 0 |
| `CODEX_API_KEY` | Test value | Same placeholder as the client | 0 |
| `OPENAI_API_KEY` | Test value | Same placeholder as the client | 0 |

All three runs saw two HTTPS filter calls and checked three files each. This tests
the srt substitution mechanism. The signed daemon's Keychain items and actual
CLI acceptance remain unverified. **Needs owner** for Claude Code's
`claude setup-token` flow and for determining which Codex login works. Do not
put real credentials in these proofs. If the ChatGPT flow needs a file that
refreshes, use a separate login in the Codex private home.

## Owner check

Use an unlocked disposable QA account with no personal credentials. Build with
`scripts/build`. Select native executables with `OD_CLAUDE` and `OD_CODEX` if
the default installations differ. The owner can run **`tests/proof/owner`**
from the repository root. Do not paste a token into a command, prompt, log or
report.

1. The first check uses three generated fake logins with a fresh project and
   home per attempt. It calls `claude -p` or `codex exec` against a loopback
   HTTPS service. Only the local endpoint can receive the request. It checks
   for the expected synthetic value and always returns HTTP 401. Client output
   is discarded. Run `tests/proof/owner --transport-only` to stop here.
2. A match means the CLI sent a masked value on this local request. Leave
   missing matches unknown. Record each candidate separately. A match cannot
   establish acceptance by the provider, interactive login, or refresh support.
   The signed daemon does not yet supply real credentials.
3. The full command then asks the owner to sign in manually for the weaker
   private-home fallback and checks `result.txt` in each fresh project. Each
   agent can read and send its own token. The CLI and approval dialog display
   the warning. The script removes its temporary files. Exit 2 includes
   incomplete transport evidence even when both coding tasks pass.

The automated rehearsal used native stand-ins only. All three fake transport
requests matched. Silent stand-ins returned unknown for all three and the
transport-only command exited 2 without sign-in. Both fixed coding tasks passed
with the working stand-ins and the terminal settings were restored. Actual
agent use **needs owner**. The approval dialog **needs QA Mac**.

References for the candidates are [Claude Code authentication](https://code.claude.com/docs/en/authentication),
[Codex authentication](https://github.com/openai/codex/blob/main/codex-rs/login/src/auth/manager.rs)
and the [Codex local test endpoint](https://github.com/openai/codex/blob/main/codex-rs/core/tests/common/test_codex_exec.rs).
Verify the installed versions on the QA Mac.

## Fresh profile regression

[Codex requires an explicit CODEX_HOME to exist](https://github.com/openai/codex/blob/main/codex-rs/utils/home-dir/src/lib.rs).
Before the fix the private profile had no agent configuration directory, and
a symlink there did not stop a stand-in. Both tests failed. The daemon now
checks a private 0700 directory for the selected CLI before launch. Both
stand-ins wrote a synthetic state file there and the symlink test stopped
before the program ran. The owner transport fixture uses fresh directories too.
