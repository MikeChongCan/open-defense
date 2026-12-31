#!/bin/bash
set -euo pipefail

[[ $(uname -sm) == 'Darwin arm64' ]]
version=$(sed -nE 's/^[[:space:]]*toolchain: "([0-9]+\.[0-9]+\.[0-9]+)"[[:space:]]*$/\1/p' workspace.blood)
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
archive="blood-$version-macos-arm64.tar.gz"
sums="$PWD/.github/ci/blood.sha256"
[[ $(awk '{print $2}' "$sums") == "$archive" ]] || {
  echo 'Update the Blood checksum with the workspace pin.' >&2
  exit 1
}

install=$(mktemp -d "${RUNNER_TEMP:?}/blood.XXXXXXXX")
cd "$install"
curl --fail --silent --show-error --location --retry 3 --proto '=https' \
  "https://github.com/anomalyco/blood/releases/download/v$version/$archive" -o "$archive"
shasum -a 256 -c "$sums"
tar -xzf "$archive"
test -s std-store/sysroot.k2
./blood --version | grep -F "blood $version "
echo "$install" >> "${GITHUB_PATH:?}"
