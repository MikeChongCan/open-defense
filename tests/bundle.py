"""Check the extracted dry-run archive without running any GUI code."""
from pathlib import Path
import plistlib
import subprocess
import sys
from tempfile import TemporaryDirectory

from build_test_app import test_app
from support import daemon, environment
from test_desktop import page

if not __debug__:
    raise SystemExit("Archive checks require Python assertions")


def run(*args):
    return subprocess.run(args, check=True, capture_output=True)


def verify(target, node=False):
    run("codesign", "--verify", "--strict", target)
    signature = run("codesign", "-d", "--verbose=4", target).stderr
    assert b"Signature=adhoc" in signature and b"runtime)" in signature, target
    raw = run("codesign", "-d", "--entitlements", "-", "--xml", target).stdout
    expected = {"com.apple.security.cs.allow-jit": True} if node else {}
    assert (plistlib.loads(raw) if raw else {}) == expected, target


app = Path(sys.argv[1]).resolve(strict=True)
contents = app / "Contents"
bin_dir = contents / "MacOS"
resources = contents / "Resources"
frameworks = contents / "Frameworks"
sparkle = frameworks / "Sparkle.framework"
framework = sparkle / "Versions/B"
info = plistlib.loads((contents / "Info.plist").read_bytes())
assert info["CFBundleIdentifier"] == "org.open-defense.desktop"
assert info["CFBundleExecutable"] == "Open Defense"
assert (resources / info["CFBundleIconFile"]).read_bytes()[:4] == b"icns"
assert info["SUEnableAutomaticChecks"] and info["SUScheduledCheckInterval"] == 25200
assert not info["SUAllowsAutomaticUpdates"] and not info["SUAutomaticallyUpdate"]
assert info["SURequireSignedFeed"] and info["SURequireFeedBundleIdentifier"]
assert info["SUVerifyUpdateBeforeExtraction"] is True
assert "SUPublicEDKey" not in info
assert info["SUFeedURL"] == "https://github.com/MikeChongCan/open-defense/releases/download/appcast/appcast.xml"
assert not (contents / "Library/LaunchAgents").exists()
assert not list(contents.rglob("desktop_fixture.py"))
assert b"desktop-test-fixture" not in (bin_dir / "Open Defense").read_bytes()
assert (resources / "srt-host/host.ts").is_file()
run("scripts/check-bundle-runtime", app)
assert plistlib.loads((framework / "Resources/Info.plist").read_bytes())["CFBundleShortVersionString"] == "2.11.2"
cli = bin_dir / "open-defense"
server = bin_dir / "open-defense-daemon"
for code in (app, cli, server, bin_dir / "open-defense-update-guard",
             frameworks / "OpenDefenseUpdates.dylib", sparkle,
             framework / "Autoupdate", framework / "Updater.app",
             framework / "XPCServices/Downloader.xpc", framework / "XPCServices/Installer.xpc"):
    verify(code)
verify(bin_dir / "node", node=True)
version = info["CFBundleVersion"]
assert info["CFBundleShortVersionString"] == version
assert run(cli, "--version").stdout.decode().strip() == f"open-defense {version}"
subprocess.run([sys.executable, "-B", "tests/sparkle_start.py", frameworks], check=True, timeout=140)

with TemporaryDirectory(prefix="od-bundle-", dir="/private/tmp") as folder:
    root = Path(folder)
    # Check the actual archive's account guard and managed EOF path without
    # a session, project or agent. Only the test copy below may run an agent.
    env = environment(root)
    refused = subprocess.run([server, "--managed"], env=dict(env, OD_ACCOUNT_HOME=folder),
                             cwd=root, input=b"", capture_output=True, timeout=5)
    assert refused.returncode == 1 and b"OD_ACCOUNT_HOME" in refused.stderr
    assert not (root / "state").exists()
    subprocess.run([server, "--managed"], env=env, cwd=root, input=b"", check=True, timeout=5)
    assert (root / "state/state.sqlite3").is_file() and not (root / "state/control.sock").exists()

    (root / "MacOS").mkdir()
    (root / "Frameworks").symlink_to(frameworks)
    probe = root / "MacOS/probe"
    run("/usr/bin/clang", "-Wall", "-Wextra", "-Werror", "tests/load-updates.c", "-o", probe)
    # Ad-hoc code has no Team ID. Only this throwaway linkage probe runs
    # without hardened runtime. Every executable in the archive must have it.
    run("codesign", "--force", "--sign", "-", "--timestamp=none", probe)
    subprocess.run([probe], check=True, env=environment(root))

    # The shipped helper always resolves the real account. Only the separate
    # test copy can run a synthetic session, even with a disposable HOME.
    test_bin = test_app(app) / "Contents/MacOS"
    project = root / "project"
    project.mkdir()
    agent = root / "agent"
    agent.write_text("#!/bin/sh\n/usr/bin/curl -q -s --max-time 3 https://denied.invalid/\n"
                     "echo bundled-agent\nexit 7\n")
    agent.chmod(0o700)
    with daemon(root, agent, test_bin / "open-defense-daemon"):
        result = subprocess.run([test_bin / "open-defense", "run", "codex"], env=environment(root, agent), cwd=project,
                                capture_output=True, timeout=20)
        # A noninteractive runner can echo its input EOF on the private PTY.
        assert result.returncode == 7 and b"Contained." in result.stderr, result
        assert result.stdout.rstrip(b"\r\n").endswith(b"bundled-agent"), result
        session = page(root)["sessions"][0]
        assert session["containment"] == "contained" and session["project"] == "project"
        event = page(root, "activity", session["id"])["events"][0]
        assert (event["host"], event["decision"], event["source"]) == ("denied.invalid", "deny", "enforced")
print("Verified archive metadata, signatures, entitlements, account guard and managed shutdown.")
print("Verified adapter linkage and windowless Sparkle startup in separate probes.")
print("Verified a synthetic contained session in the separate QA copy.")
