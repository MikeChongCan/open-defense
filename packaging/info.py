"""Write the app metadata. Only a public EdDSA verification key belongs here."""
import base64
import os
from pathlib import Path
import plistlib
import re
import sys

contents, version = sys.argv[1:]
if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
    raise SystemExit("Expected a numeric three-part CLI version")
info = dict(
    CFBundleDevelopmentRegion="en",
    CFBundleDisplayName="Open Defense",
    CFBundleExecutable="Open Defense",
    CFBundleIconFile="OpenDefense.icns",
    CFBundleIdentifier="org.open-defense.desktop",
    CFBundleInfoDictionaryVersion="6.0",
    CFBundleName="Open Defense",
    CFBundlePackageType="APPL",
    CFBundleShortVersionString=version,
    CFBundleVersion=version,
    LSApplicationCategoryType="public.app-category.developer-tools",
    LSMinimumSystemVersion="15.0",
    NSHighResolutionCapable=True,
    NSPrincipalClass="NSApplication",
    SUEnableAutomaticChecks=True,
    SUScheduledCheckInterval=25200,
    SUFeedURL="https://github.com/MikeChongCan/open-defense/releases/download/appcast/appcast.xml",
    SUAllowsAutomaticUpdates=False,
    SUAutomaticallyUpdate=False,
    SUEnableSystemProfiling=False,
    SURequireSignedFeed=True,
    SUVerifyUpdateBeforeExtraction=True,
    SURequireFeedBundleIdentifier=True,
)
public = os.environ.get("SUPublicEDKey")
if public:
    if not re.fullmatch(r"[a-zA-Z0-9+/]{43}=", public) or len(base64.b64decode(public, validate=True)) != 32:
        raise SystemExit("SUPublicEDKey must be a base64-encoded 32-byte public key")
    info["SUPublicEDKey"] = public
(Path(contents) / "Info.plist").write_bytes(plistlib.dumps(info))
