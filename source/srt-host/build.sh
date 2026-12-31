#!/bin/bash
# Build the private runtime without a global Node install or install scripts.
set -euo pipefail
[[ $(uname -sm) == 'Darwin arm64' ]]
cd "$(dirname "$0")/../.."
src="$PWD/source/srt-host"
cache="$PWD/.build/runtime-cache"
bundle="$PWD/.build/srt-host"
version=$(sed -nE 's/.*"node": "([0-9]+\.[0-9]+\.[0-9]+)".*/\1/p' "$src/package.json")
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
archive="node-v$version-darwin-arm64.tar.gz"
[[ $(awk '{print $2}' "$src/node.sha256") == "$archive" ]]
mkdir -p "$cache" "$bundle"
cd "$cache"
if [[ ! -f $archive ]]; then
  curl --fail --silent --show-error --location --retry 3 --proto '=https' \
    "https://nodejs.org/dist/v$version/$archive" -o "$archive.download"
  mv "$archive.download" "$archive"
fi
shasum -a 256 -c "$src/node.sha256"
tar -xzf "$archive" --strip-components=1 "node-v$version-darwin-arm64/bin/node" \
  "node-v$version-darwin-arm64/lib/node_modules/npm" "node-v$version-darwin-arm64/LICENSE"
[[ $(bin/node --version) == "v$version" ]]
# Replacing the contents of a running signed Mach-O can invalidate its cached
# signature on macOS. Install a new inode and leave existing sessions alone.
if ! cmp -s bin/node "$bundle/node"; then
  stage=$(mktemp "$bundle/.node.XXXXXXXX")
  cp bin/node "$stage"
  chmod 755 "$stage"
  mv -f "$stage" "$bundle/node"
fi
cp LICENSE "$bundle"
function bundled_npm() {
  env -i PATH=/usr/bin:/bin HOME="$cache" "$cache/bin/node" \
    "$cache/lib/node_modules/npm/bin/npm-cli.js" --ignore-scripts --no-audit --no-fund "$@"
}
if [[ ${1:-} == --lock ]]; then
  cd "$src"
  bundled_npm install --package-lock-only
  exit
fi
cd "$bundle"
cp "$src/package.json" "$src/package-lock.json" "$src"/*.mjs "$src"/*.ts .
bundled_npm ci
