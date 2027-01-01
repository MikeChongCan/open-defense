"""Start the pinned framework in a temporary bundle without opening a window."""
from pathlib import Path
import plistlib
import subprocess
import sys
from tempfile import TemporaryDirectory
import uuid

frameworks = Path(sys.argv[1]).resolve(strict=True)
with TemporaryDirectory(prefix="od-sparkle-", dir="/private/tmp") as folder:
    root = Path(folder)
    env = {"HOME": folder, "CFFIXED_USER_HOME": folder, "TMPDIR": folder, "PATH": "/usr/bin:/bin"}
    # Only the disposable public half leaves Node. No Keychain operations.
    key = root / "public.txt"
    subprocess.run([".build/srt-host/node", "-e", """
        const { publicKey } = require('node:crypto').generateKeyPairSync('ed25519')
        const data = Buffer.from(publicKey.export({ format: 'jwk' }).x, 'base64url')
        require('node:fs').writeFileSync(process.argv[1], data.toString('base64'), { mode: 0o600 })
    """, key], check=True, env=env, timeout=20)
    contents = root / "Probe.app/Contents"
    (contents / "MacOS").mkdir(parents=True)
    subprocess.run([sys.executable, "-B", "packaging/info.py", contents, "1.2.3"],
                   env=dict(env, SUPublicEDKey=key.read_text()), check=True)
    info = contents / "Info.plist"
    settings = plistlib.loads(info.read_bytes())
    # Isolate Sparkle's preferences from every installed app.
    settings["CFBundleIdentifier"] = "org.open-defense.probe." + uuid.uuid4().hex
    info.write_bytes(plistlib.dumps(settings))
    probe = contents / "MacOS" / settings["CFBundleExecutable"]
    for source in ("tests/sparkle-start.m", "tests/sparkle-choices.m"):
        subprocess.run(["/usr/bin/clang", "-fobjc-arc", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                        "-F", frameworks, "-framework", "AppKit", "-framework", "Sparkle", "-rpath", frameworks,
                        source, "-o", probe], check=True, timeout=90)
        subprocess.run([probe], check=True, env=env, timeout=15)
