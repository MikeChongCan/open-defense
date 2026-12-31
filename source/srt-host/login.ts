import { randomBytes } from 'node:crypto'
import { closeSync, constants, fstatSync, lstatSync, openSync, readSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'

const files: Record<string, string> = { claude: '.claude/.credentials.json', codex: '.codex/auth.json' }
const limit = 256 * 1024

type Login = { text: string, changed: number }

// The agent can write this file. Accept only a small, private, regular file
// that holds one JSON object. Never follow a link.
function read(file: string): Login | undefined {
  let fd: number
  try {
    fd = openSync(file, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK)
  } catch { return }
  try {
    const stat = fstatSync(fd)
    if (!stat.isFile() || stat.nlink !== 1 || stat.uid !== process.geteuid!() || stat.size > limit) return
    const data = Buffer.alloc(limit + 1)
    const text = data.toString('utf8', 0, readSync(fd, data, 0, data.length, 0))
    const value: unknown = JSON.parse(text)
    if (value === null || typeof value !== 'object' || Array.isArray(value)) return
    return { text, changed: stat.mtimeMs }
  } catch { return } finally { closeSync(fd) }
}

function write(file: string, text: string) {
  const stage = join(dirname(file), '.login-' + randomBytes(12).toString('hex'))
  try {
    writeFileSync(stage, text, { flag: 'wx', mode: 0o600 })
    renameSync(stage, file)
  } finally { rmSync(stage, { force: true }) }
}

/**
 * Give one project's private home a copy of the agent's login. Only this file
 * is shared between projects. Call the result after the agent has ended.
 */
export function shareLogin(agent: string, home: string, folder: string): () => void {
  if (!Object.hasOwn(files, agent)) throw new Error('Unknown agent')
  const own = join(home, files[agent])
  const shared = join(folder, 'login.json')
  const local = read(own)
  const saved = read(shared)
  // The home is newer if an earlier session ended before it could save.
  if (local && local.text !== saved?.text && local.changed > (saved?.changed ?? 0)) write(shared, local.text)
  else if (saved && local?.text !== saved.text) write(own, saved.text)
  const before = read(own)?.text
  return () => {
    const after = read(own)
    if (after && after.text !== before) write(shared, after.text)
    // The user signed out in this session.
    if (before && !lstatSync(own, { throwIfNoEntry: false })) rmSync(shared, { force: true })
  }
}
