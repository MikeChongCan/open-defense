# Open Defense for macOS

Experimental. Use disposable projects and synthetic agents. The window shows what the daemon
recorded. It cannot establish the safety of a project or the contents of a connection.

## Build and run

On Apple silicon with macOS 15 or later, install the Blood toolchain pinned in
`workspace.blood`. Run `scripts/bundle` to build and ad-hoc sign `.build/Open Defense.app`.
It contains the desktop, CLI, daemon, Node and srt-host. The version comes from
`od_protocol.VERSION` in `source/packages/protocol/labels.blood`.

Opening the bundle starts its daemon. **Stop Daemon** and quitting close a private pipe.
The daemon refuses new sessions and waits for existing sessions and their helpers to finish.
**Start Daemon** starts it again. The app leaves a separately started daemon running and
labels it **Started separately**. No login item is registered. With the unbundled
`.build/open-defense-desktop`, start `.build/open-defense-daemon` yourself. Use the same
`OD_STATE` for the app, daemon and CLI. The default is `$HOME/.open-defense`.

The daemon migrates a version 1 database to version 2 in a transaction. Make a backup with
the daemon stopped before trying the build. The old daemon cannot read version 2. Old rows
keep their policy, decisions and times. Missing project, containment, source, host and
method information appears as **unknown**. The project label is the last path component.
The proxy records host and method without the request path, headers or body.

## Use the window

| Shortcut | Action |
|---|---|
| Command-1 to Command-4 | Sessions, Activity, Policy, Findings |
| Up and Down | Select a row. The selected row has a checkmark. |
| Right and Left | Open the selected session's Activity and return to Sessions. |
| Page Down, Page Up, Home | Older, newer, latest page |
| Command-R | Refresh immediately |
| Tab, Shift-Tab, Space or Return | Move between controls and activate one. |

Each read returns up to nine rows. The latest page refreshes about once a second. Older
pages keep their upper ID bound as new rows arrive. **Denied** selects denied decisions.
**Unknown** selects events without a known source, host or method. The source describes the
decision. An enforced CONNECT does not prove what passed through the connection. DNS,
content and account coverage are separate. Uncontained sessions report only their lifetime
when the daemon is available. There is no scanner yet.

**Review Change…** invokes the same `--review` flow as a direct launch. A proposal expires
after three minutes. Approval requires a matching Developer ID team, the desktop identifier,
a valid one-use ticket and Touch ID or the owner's password. The ad-hoc build cannot approve.
The [VoiceOver proof](tests/proof/voiceover.md) runs only with `--voiceover-proof`.
For disposable test data, `python3 -B tests/desktop_fixture.py` creates a new temporary
directory and prints its path. Use its `state` subdirectory as `OD_STATE`. The fixture
is separate from the app and requires `scripts/build` first.

## Updates

Sparkle 2.11.2 checks every seven hours while running. **Check for Updates…** starts a
manual check. The verification key comes from the public build setting `SUPublicEDKey`.
With no public key the menu action is disabled and the app makes no update checks.
Ad-hoc code has no Team ID. The hardened desktop requires the adapter and Sparkle to
be signed by the same team. The dry run tests adapter linkage with a separate ad-hoc
probe outside the bundle. A real update needs a Developer ID build.
Automatic downloads are disabled so every install waits for session shutdown.

The feed has one fixed URL for both releases and pre-releases.

`https://github.com/MikeChongCan/open-defense/releases/download/appcast/appcast.xml`

GitHub's `latest` redirect excludes pre-releases. Keep a published, mutable release tagged
`appcast` for the signed XML. Publish the ZIP under the tag `v<version>` first. Verify that
the enclosure URL serves the exact ZIP, then replace the XML asset on `appcast`. All users
of this feed can receive a pre-release. Each version must be numerically greater than the
previous one. Preserve the XML bytes. Sparkle verifies the feed, bundle ID and ZIP.

Once the user chooses Install, the app tells its own daemon to stop accepting sessions.
A separately started daemon must be stopped by its operator. Each daemon and each independent
uncontained CLI holds a shared lock in the state directory. Bundled tools also share a lock
for the canonical installation path under `$HOME/.open-defense`, even with different
`OD_STATE` directories. This build assumes one login home per installation. Sparkle waits
for exclusive access before downloading. Canceling while waiting lets the app restart its
own daemon. During replacement, each `update.lock` holds the target version so the old binaries
cannot start a session in the relaunch gap. The new app clears the markers and starts its daemon.
If installation is interrupted after staging, restore the signed target version before
restarting. Do not delete the marker while an installer might still run.

## Prepare local artifacts

`scripts/release --dry-run` builds and ad-hoc signs the bundle, creates and extracts the
ZIP, verifies nested signatures and entitlements, and runs a synthetic contained session.
It produces an unsigned `appcast.dry-run.xml`. Never publish these artifacts.

For a real release, the owner supplies the Developer ID Application identity, an existing
`asc` profile with notarization access, the public verification key and a dedicated
Sparkle signing account. Do not pass private key material.

```sh
SUPublicEDKey="$PUBLIC_KEY" scripts/release --identity "$IDENTITY" \
  --profile "$PROFILE" --sparkle-account "$ACCOUNT"
```

The script signs nested code first, enables hardened runtime and requests timestamps.
Only Node gets the JIT entitlement. It submits a ZIP with `asc`, staples and validates the
app, archives the stapled copy, validates the extracted copy and signs and verifies the
appcast and ZIP with Sparkle's tools. The final line names the local artifact directory.
The script publishes nothing.
