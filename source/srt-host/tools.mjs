import { randomBytes } from 'node:crypto'
import { mkdirSync, renameSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

// macOS mktemp ignores TMPDIR if no template is given. It uses a folder that all
// programs of the user share, and that folder stays closed. Use the private one.
const mktemp = `#!/bin/sh
flags=
prefix=tmp
while getopts ':dqt:u' option; do
  case $option in
    t) prefix=$OPTARG ;;
    d | q | u) flags="$flags -$option" ;;
    *) exec /usr/bin/mktemp "$@" ;;
  esac
done
[ "$#" -lt "$OPTIND" ] || exec /usr/bin/mktemp "$@"
exec /usr/bin/mktemp $flags "$TMPDIR/$prefix.XXXXXXXXXX"
`

/** Write the replacement tools. The agent can run them but cannot change them. */
export function installTools(home) {
  const folder = join(home, 'bin')
  mkdirSync(folder, { recursive: true, mode: 0o700 })
  const stage = join(folder, '.' + randomBytes(12).toString('hex'))
  writeFileSync(stage, mktemp, { flag: 'wx', mode: 0o700 })
  renameSync(stage, join(folder, 'mktemp'))
}
