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
