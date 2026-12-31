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
