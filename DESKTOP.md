# Open Defense for macOS

Experimental. Use disposable projects and synthetic agents. The window shows what the daemon
recorded. It cannot establish the safety of a project or the contents of a connection.

## Build and run

On Apple silicon with macOS 15 or later, install the Blood toolchain pinned in
`workspace.blood`. Run `scripts/bundle` to build and ad-hoc sign `.build/Open Defense.app`.
It contains the desktop, CLI, daemon, Node, srt-host and an update guard. The version comes
from `od_protocol.VERSION` in `source/packages/protocol/labels.blood`.

Opening the bundle requests a managed daemon. **Stop Daemon** and quitting close a private
pipe. The daemon stops accepting new sessions and lets existing sessions finish.
**Start Daemon** starts it again. The app leaves a separately started daemon running and
labels it **Started separately**. The build does not register a login item. The unbundled
`.build/open-defense-desktop` requires a separately started daemon. Use the same `OD_STATE`
for all three programs. The default is `$HOME/.open-defense`.

The daemon migrates a version 1 database to version 2 in a transaction. Make a backup with
the daemon stopped before trying the build. The old daemon cannot read version 2. Old rows
keep their policy, decisions and times. Missing project, containment, source, host and
method information appears as **unknown**. The project label is the last path component.
The proxy records host and method without the request path, headers or body.

### Use only the test copy for synthetic sessions

The release helper gets the account home from macOS. Changing `HOME` alone does not isolate
a test. The daemon refuses `OD_ACCOUNT_HOME`. After `scripts/bundle`, run the following commands
on the QA Mac with the keyless ad-hoc build.

```sh
python3 -B tests/build_test_app.py
root=$(python3 -B tests/desktop_fixture.py)
bin="$PWD/.build/test/Open Defense.app/Contents/MacOS"
```

The first command makes a separate ad-hoc QA app in `.build/test`. Only this copy uses the
test helper that requires a synthetic account home. The second creates a disposable state
and an agent fixture. Set `HOME="$root"`, `OD_STATE="$root/state"`, `OD_CLAUDE="$root/agent"`
and `OD_CODEX="$root/agent"` for both the app and CLI in `$bin`. Use `$root/project` as
the working directory for the CLI. Never ship the QA copy. Recreate it after a build or
a run of `scripts/test-core`.

## Use the window

| Shortcut | Action |
|---|---|
| Command-1 to Command-4 | Sessions, Activity, Policy, Findings |
| Up and Down | Select a row. The selected row has a checkmark. |
| Right and Left | Open the selected session's Activity and return to Sessions. |
| Page Down, Page Up, Home | Older, newer, latest page |
| Command-R | Refresh immediately |
| Tab, Shift-Tab, Space or Return | Move between controls and activate one. |

Each read returns up to nine table rows. The app polls about once a second. Older pages
keep their upper ID bound as new rows arrive. If the selected session leaves the visible
page, the table identifies the new selection. Activity refreshes the session's state and
mode on every read, including when a filter matches no events. **Denied** selects denied
decisions. **Unknown** selects events without a known source, host or method.

An enforced CONNECT does not show what passed through the connection. DNS, content and
account coverage are separate. An explicitly uncontained run can report its lifetime to
the daemon. A supervisor holds the locks until the agent exits, even if the CLI is killed.
The supervisor waits up to two seconds for the observation reply. A draining daemon
refuses the run. With no reply the uncontained run can continue without observation.
There is no scanner yet.

**Review Change…** invokes the existing `--review` flow. Approval requires a matching
Developer ID team, the desktop identifier, a valid one-use ticket and Touch ID or the
owner's password. The ad-hoc build cannot approve. After a refusal, open the Developer ID
build, run `open-defense propose` with the agent and mode again, and choose **Review Change…**
within three minutes. The [VoiceOver proof](tests/proof/voiceover.md) requires `--voiceover-proof`.

## Updates

The app configures Sparkle 2.11.2 for checks every seven hours while running and a manual
**Check for Updates…** command. The public build setting is `SUPublicEDKey`. Without it the
menu action is disabled. Automatic downloads are disabled. The configuration requires a
signed feed, a matching bundle ID and verification before extraction.

The feed has one fixed URL for both releases and pre-releases.

`https://github.com/MikeChongCan/open-defense/releases/download/appcast/appcast.xml`

GitHub's `latest` redirect excludes pre-releases. Keep a published, mutable release tagged
`appcast` for the signed XML. Publish the ZIP under the tag `v<version>` first. Verify that
the enclosure URL serves the exact ZIP, then replace the XML asset on `appcast`. All users
of this feed can receive a pre-release. Each version must be numerically greater than the
previous one. Preserve the XML bytes.

### Sessions and restart

A daemon and each uncontained supervisor hold shared locks. One lock is in the state
directory. Bundled programs also lock the installation path under `$HOME/.open-defense`,
so different state directories coordinate under the same login home. Do not share one
installation across login homes.

Checks and downloads leave the locks available. After download, Sparkle calls
`willExtractUpdate` before it launches the installer. This is the last safe point to wait.
Once staged, Sparkle can finish installation on host termination even before the relaunch
prompt. The app asks its own daemon to drain. Finish running sessions and stop any daemon
you started separately. **Quit Without Updating** exits before Sparkle can stage the update.

The app takes both exclusive locks and passes open descriptors to a separate guard. The
guard follows Sparkle's one-shot `org.open-defense.desktop-sparkle-updater` job across
controller exit. It watches for process exit and checks the job again if macOS denies the
watch. The app checks for the job before consenting to relaunch. When the installer exits,
the guard releases the locks. A restarted app retries daemon startup while the guard is
busy. Leftover bytes in `update.lock` have no effect on any version. Leave the files in place.

The job label and the deprecated `SMJobCopyDictionary` lookup depend on Sparkle and macOS.
Recheck both with a signed installation on each upgrade. Synthetic process tests substitute
the job lookup. They do not prove a real installation, a scheduled check or a relaunch.

## Prepare local artifacts

`scripts/release --dry-run` builds and ad-hoc signs the bundle, creates and extracts the
ZIP, and checks the production helper, signatures and entitlements. A disposable process
loads the adapter outside hardened runtime because ad-hoc signatures have no Team ID.
A windowless probe starts the real framework with a temporary public key and no update
check. Only a separate QA copy runs a synthetic contained session. The dry run creates
an unsigned `appcast.dry-run.xml`. Never publish these artifacts.

For a real release, the owner supplies the Developer ID Application identity, an existing
`asc` profile with notarization access, the public verification key and a dedicated
Sparkle signing account. Do not pass private key material.

```sh
SUPublicEDKey="$PUBLIC_KEY" scripts/release --identity "$IDENTITY" \
  --profile "$PROFILE" --sparkle-account "$ACCOUNT"
```

Before Developer ID signing or notarization, the script compares the embedded key and
build setting with the account's public key from Sparkle's lookup-only `generate_keys -p`.
It then signs nested code first with hardened runtime and timestamps. Only Node gets the
JIT entitlement. The remaining steps submit a ZIP with `asc`, staple and validate the app,
archive the stapled copy, validate the extracted copy, and sign and verify the appcast
and ZIP with Sparkle's tools. The final line names the local artifact directory. These
real signing and submission steps require owner validation. The script publishes nothing.
