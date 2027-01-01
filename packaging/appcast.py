"""Create an unsigned preview or verify the feed emitted by Sparkle."""
import base64
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

mode, feed_path, archive_path, version, prefix = sys.argv[1:]
feed = Path(feed_path)
archive = Path(archive_path)
url = prefix + archive.name
size = str(archive.stat().st_size)
namespace = "http://www.andymatuschak.org/xml-namespaces/sparkle"
sparkle = "{" + namespace + "}"
identifier = "org.open-defense.desktop"


def require(value, message):
    if not value:
        raise SystemExit(message)


if mode == "preview":
    # generate_appcast always uses a private key. Keep this preview separate
    # from any publishable feed and never synthesize a signature.
    ET.register_namespace("sparkle", namespace)
    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "Open Defense (unsigned dry run)"
    ET.SubElement(channel, sparkle + "bundleIdentifier").text = identifier
    item = ET.SubElement(channel, "item")
    ET.SubElement(item, "title").text = version
    ET.SubElement(item, sparkle + "version").text = version
    ET.SubElement(item, sparkle + "shortVersionString").text = version
    ET.SubElement(item, sparkle + "minimumSystemVersion").text = "15.0"
    ET.SubElement(item, "enclosure", url=url, length=size, type="application/octet-stream")
    ET.indent(rss)
    ET.ElementTree(rss).write(feed, encoding="utf-8", xml_declaration=True)
elif mode != "verify":
    raise SystemExit("Expected preview or verify")

channel = ET.parse(feed).find("channel")
require(channel is not None, "Appcast channel missing")
require(channel.findtext(sparkle + "bundleIdentifier") == identifier, "Wrong appcast bundle ID")
items = [entry for entry in channel.findall("item") if entry.findtext(sparkle + "version") == version]
require(len(items) == 1, "Expected one appcast item for the CLI version")
enclosure = items[0].find("enclosure")
require(enclosure is not None and enclosure.get("url") == url, "Wrong appcast URL")
require(enclosure.get("length") == size, "Wrong appcast archive size")
signature = enclosure.get(sparkle + "edSignature")
if mode == "verify":
    require(signature and len(base64.b64decode(signature, validate=True)) == 64, "Missing EdDSA signature")
    print(signature)
else:
    require(signature is None, "A dry run must not sign anything with EdDSA")
