"""Create a separate ad-hoc QA bundle. Never launch a session in the input app."""
from pathlib import Path
import plistlib
import shutil
import subprocess

from support import BUILD


def test_app(source):
    source = source.resolve(strict=True)
    subprocess.run(["scripts/check-bundle-runtime", source], check=True)
    subprocess.run(["codesign", "--verify", "--strict", source], check=True)
    signature = subprocess.run(["codesign", "-d", "--verbose=4", source], check=True, capture_output=True)
    info = plistlib.loads((source / "Contents/Info.plist").read_bytes())
    if b"Signature=adhoc" not in signature.stderr or "SUPublicEDKey" in info:
        raise ValueError("QA requires a keyless ad-hoc bundle")
    subprocess.run(["scripts/build-test"], check=True)
    copy = BUILD / "Open Defense.app"
    subprocess.run(["ditto", "--noextattr", "--noqtn", "--norsrc", source, copy], check=True)
    account = copy / "Contents/Resources/srt-host/account.mjs"
    shutil.copyfile(BUILD / "srt-host/account.mjs", account)
    subprocess.run(["codesign", "--force", "--sign", "-", "--options", "runtime",
                    "--timestamp=none", copy], check=True)
    subprocess.run(["codesign", "--verify", "--strict", copy], check=True)
    if account.read_bytes() != Path("tests/host/account.mjs").read_bytes() or (
            account.read_bytes() == Path("source/srt-host/account.mjs").read_bytes()):
        raise ValueError("The QA copy must use the synthetic account module")
    subprocess.run(["scripts/check-bundle-runtime", source], check=True)
    return copy


if __name__ == "__main__":
    print(test_app(Path(".build/Open Defense.app")))
