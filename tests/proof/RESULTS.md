# Design proofs

## Setup and limits

Measurements on 2026-12-31 use a Mac17,6, Apple M5 Max, 128 GiB, macOS 27.3 (26C62),
arm64, Blood 0.0.28. The proxy tests use Node 24.24.0 and srt 0.0.84.
Each test uses a new directory, a clean environment and synthetic data only.
No system proxy or trust store changes. No active user profile or sign-in.

- Stream a numbered record each second for 1,800 seconds over a loopback HTTPS origin
  through srt. Check the exact order, total count and end-to-end latency of each record.
  The maximum permitted delay is 2,000 ms. A short run is a smoke test only.
- Compare one harmless resolver operation inside the sandbox with the proxy callbacks.
  Count lookups requested by the fixture and events seen by the proxy. No claim about
  packets on the wire or unrelated processes.
- Use a new test marker in each Keychain with a positive control on either side of the
  sandbox attempt. Missing entitlements or a failed control leave the outcome unknown.
- Run the [Blood receiver](soak/README.md) at 10 events/s for five warm-up minutes
  and 24 measured hours. Require all 864,000 measured acknowledgments, exit 0 and
  last-hour mean RSS at most 120% of the first hour after warm-up.

## Results

- The short receiver run acknowledged 500 of 500 records. It rejected a sequence gap
  and an oversized line. The 24-hour run started at 13:18 UTC. Read
  `.scratch/soak-proof/real/rss.csv` for progress and
  `.scratch/soak-proof/real/result.json` after exit. Only `status: pass` counts.
  The first measured hour had 60 samples with a mean RSS of 1,833.6 KiB.
  The last-hour mean must be at most 2,200.32 KiB. The final result is pending.
  This measures a bounded in-memory event receiver. SQLite is outside this test.
- The [VoiceOver proof](voiceover.md) built. Window and VoiceOver need a QA Mac.
- Claude Code and Codex sign-in, coding and real HTTPS and WebSocket coverage need
  the owner. No existing login was imported.
- The initial short stream got ENOTFOUND resolving the proxy's localhost address.
  With the proxy address set to 127.0.0.1, the short run received 5/5 ordered
  records. The HTTPS filter matched the synthetic payload and fake account.
- A synthetic TLS WebSocket upgrade got ECONNRESET after one connection callback.
  Zero request callbacks and zero origin upgrades were seen. srt 0.0.84 refuses
  upgrades. Its WebSocket coverage is unknown. Real client fallback needs the owner.
- The pinned srt source writes a temporary private key in its default CA path.
  The proof passes an in-memory pair and checks for an empty key path, a public
  trust bundle and no private key material in the proxy temporary directory.
- `tests/proof/run dns` attempted one fixed example.com lookup. It did not resolve.
  The proxy saw 0 of 1 attempts. This does not prove that DNS is closed.
- The [Keychain fixture](keychain/README.md) read its own login marker before and
  after the sandbox check. Inside, the same read returned -25300. Cleanup succeeded.
  The data-protection add returned -34018 (missing entitlement). No second marker
  was created. The combined check exited 2 and needs an entitled QA build.
- After building, the owner can run `tests/proof/owner` on a disposable QA Mac.
  The script uses fresh projects and profiles and checks a fixed coding task.
  It removes the temporary profiles on exit. No login or transcript is copied.
  Agent-specific sign-in, HTTPS payload and account visibility, WebSocket fallback
  and coding remain unverified for both agents. The synthetic stream cannot prove them.

Reproduce the proxy checks after `source/srt-host/build.sh` with
`tests/proof/run stream short`, `tests/proof/run stream ws` and
`tests/proof/run stream full`. The last command takes 30 minutes.

The 30-minute loopback HTTPS run started at 13:21:45 UTC and ended at
13:51:46 UTC. All 1,800 numbered records arrived in order. The largest delay
from the fixed schedule was 49.31 ms, below the 2,000 ms limit. The filter
matched the synthetic payload and fake account and the origin received the
payload. There was one connection callback and one request callback.

For the follow-up DNS control on the same Mac, run the same fixed
`example.com` lookup five times outside srt and five times inside. Compare successes
and callback counts. A missing proxy event is a coverage gap even if the resolver fails.

All five outside lookups resolved. None of the five inside lookups resolved.
The proxy observed 0 of 5 attempts. No packet capture was used. This result covers
the test resolver on this Mac only. Keep DNS coverage unknown.

The protected-directory regression initially started the stand-in when the
synthetic project itself was named `.codex`. The revised policy refused all five
settings, Git hook and key folder cases. The normal project still passed.

## Final profile check

Repeat the same 1,800-record, 1 Hz, 2,000 ms maximum stream on the Mac above
after adding the startup read check. Repeat the synthetic Keychain controls
with this profile. The data-protection check still requires the correct entitlement.

Use the same limits for a further run after explicitly denying both Keychain
directories. Use a fake file at the private-home Keychain path for each agent.
Require both a denied read and a denied write, while ordinary private-home
output still works. Check both planted Keychain controls again.

For each login candidate, send a generated test value through a masked
environment variable to a loopback HTTPS service under two different host
names. Both requests must arrive. Only the exact injection host may receive the
value. Check the synthetic process environment, arguments, process listing,
files and output for the value. The limit is zero occurrences in these checks.
No agent login, external API or real credential is part of this test.

The private-home fixture could read the planted file before the explicit deny.
With the new profile, reads and writes failed for both agents. Ordinary
private files worked and each agent was denied the other agent's marker. All
six protected project roots were rejected. The Keychain tests after the
startup check and after the explicit deny both returned the same results as
above. The login marker was removed in both runs. Apple documents
[-34018 as a missing entitlement](https://developer.apple.com/documentation/security/errsecmissingentitlement).
Do not infer data-protection Keychain isolation from a failed setup.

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

## Repeated stream checks

Use the same Mac, 1 Hz workload and 2,000 ms delay limit for each run.

- After the startup read check, the 14:02:32 to 14:32:33 UTC run delivered
  all 1,800 records in order. The largest delay was 4.38 ms.
- With both Keychain directories denied, the 14:13:57 to 14:43:57 UTC stream
  delivered all 1,800 records in order, with a maximum delay of 3.17 ms.
  The launcher changed while it was running and reported a shell parse error
  after the stream. The temporary directory was cleaned. Exclude this run
  from the acceptance result.
- Repeat with the unchanged launcher and helper from the build with fresh
  configuration directories. Require a clean exit in addition to the stream
  assertions.
