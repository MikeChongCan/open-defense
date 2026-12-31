import { execFile } from 'node:child_process'
import { closeSync, constants, openSync, readFileSync, readSync, realpathSync } from 'node:fs'
import { readdir } from 'node:fs/promises'
import { dirname, isAbsolute, join } from 'node:path'
import { promisify } from 'node:util'
import { Protection } from './links.mjs'
import { inside, pool, present, Refused } from './names.mjs'

const run = promisify(execFile)
const scanLimit = 9000

/** Read the start of a file without waiting on a pipe. */
function head(path) {
  const fd = openSync(path, constants.O_RDONLY | constants.O_NONBLOCK)
  try {
    const data = Buffer.alloc(4096)
    return data.toString('utf8', 0, readSync(fd, data, 0, data.length, 0))
  } finally { closeSync(fd) }
}

// Keep each `..` in the path. After a link it leads to the parent of the target.
const from = (folder, path) => path.startsWith('/') ? path : folder + '/' + path

function real(path) {
  try { return realpathSync.native(path) } catch { return path }
}

/** Git accepts a repository only if HEAD is a link, a ref or an object name. */
function isHead(path, entry) {
  return entry.isSymbolicLink() || (entry.isFile() && /^(ref:|[0-9a-f]{40})/i.test(head(path)))
}

/** The repository and shared folders that a .git file, folder or link selects. */
function repository(entry, worktree) {
  let folder = entry
  if (worktree && present(real(entry))?.isFile()) {
    const target = head(entry).match(/^gitdir: ([^\r\n]+)/)?.[1]
    if (!target) return
    folder = from(worktree, target)
  }
  const pointer = folder + '/commondir'
  const common = present(real(pointer))?.isFile() ? from(folder, head(pointer).trim()) : folder
  return { folder, common, worktree }
}

/**
 * Find each repository and each agent file in the project. Folders are read in
 * parallel, because most of the time is spent in the kernel.
 */
async function scan(root, protection, names, skip) {
  const repos = []
  const agent = []
  const files = []
  const folders = [root]
  function check(folder, entry) {
    const path = join(folder, entry.name)
    const name = entry.name.toLowerCase()
    if (names.has(name)) agent.push(path)
    if (name === '.git') repos.push(repository(path, folder))
    else if (name === 'head' && isHead(path, entry)) repos.push(repository(folder))
    else if (entry.isDirectory() && path !== skip) folders.push(path)
  }
  await pool(() => folders.pop(), async folder => {
    const entries = await readdir(folder, { withFileTypes: true })
    protection.checkTime()
    protection.lists.set(folder, entries)
    for (const entry of entries) check(folder, entry)
    if (!skip) files.push({ folder, names: entries.filter(entry => entry.isFile()).map(entry => entry.name) })
  })
  return { repos, agent, files }
}

/**
 * Repositories that contain the project, the agent files up to the last one, and
 * the root of the largest one. A repository in the account's home folder is not
 * scanned, because it would include all of the user's files.
 */
function above(project, account, names) {
  const repos = []
  const agent = []
  let waiting = []
  let root
  for (let folder = dirname(project); folder !== '/'; folder = dirname(folder)) {
    // The account's own agent profile is not project data.
    if (folder !== account) waiting.push(...[...names].map(name => join(folder, name)).filter(present))
    if (!present(join(folder, '.git'))) continue
    repos.push(repository(join(folder, '.git'), folder))
    agent.push(...waiting)
    waiting = []
    if (!inside(folder, account)) root = folder
  }
  return { repos, agent, root }
}

// Do not use the /usr/bin/git shim. It opens an installer window if the
// developer tools are missing. No program or folder comes from the project.
async function findGit() {
  const developer = await run('/usr/bin/xcode-select', ['-p'], { cwd: '/', env: {}, timeout: 5000 })
    .then(result => [result.stdout.trim()], () => [])
  const programs = [...developer, '/Library/Developer/CommandLineTools'].map(path => join(path, 'usr/bin/git'))
  const git = [...programs, '/opt/homebrew/bin/git'].find(path => isAbsolute(path) && present(path))
  if (!git) throw new Refused('git-settings')
  return git
}

/** Read git settings files, and each file that they can include. */
class Settings {
  constructor(git, account, protection) {
    Object.assign(this, { git, account, protection })
  }

  /** `git config --list` only parses files. It starts no hook, filter or monitor. */
  async list(args) {
    const { stdout } = await run(this.git, ['config', ...args, '--list', '-z'], {
      cwd: '/', timeout: 5000, maxBuffer: 4 << 20, env: { HOME: this.account, PATH: '/usr/bin:/bin' },
    })
    return stdout.split('\0').slice(0, -1)
  }

  /** The system and account settings. They apply to each repository. */
  async shared() {
    const fields = await this.list(['--show-origin', '--includes'])
    const files = fields.filter((_, i) => i % 2 === 0).map(origin => origin.replace(/^file:/, ''))
    const seen = new Set()
    const values = []
    for (const file of new Set(files.filter(isAbsolute))) values.push(...await this.file(file, seen))
    return values
  }

  /**
   * The hook folders that a file names. An `includeIf` counts also if its
   * condition is false now, because a new branch can make it true.
   */
  async file(path, seen) {
    await this.protection.protect(path)
    const place = real(path)
    if (seen.has(place) || !present(place)) return []
    seen.add(place)
    const values = []
    for (const item of await this.list(['--file', place, '--no-includes'])) {
      const split = item.indexOf('\n')
      if (split === -1) continue
      const key = item.slice(0, split).toLowerCase()
      const value = item.slice(split + 1)
      if (key === 'core.hookspath' || key === 'core.worktree') values.push({ key, value: this.expand(value) })
      if (/^include(if\..*)?\.path$/s.test(key))
        values.push(...await this.file(from(dirname(path), this.expand(value)), seen))
    }
    return values
  }

  expand(value) {
    if (/^~[^/]|^%\(/.test(value)) throw new Refused('git-settings')
    return value.replace(/^~(?=\/|$)/, this.account)
  }
}

async function protectRepository({ folder, common, worktree }, settings, shared, protection, project) {
  for (const path of new Set([folder, common]))
    protection.protect(path, { named: path.endsWith('/.git') })
  const files = [common + '/config', folder + '/config.worktree'].filter(path => present(real(path)))
  const seen = new Set()
  const values = [...shared]
  // Thousands of nested repositories can exist. A key or section name is always
  // plain text in the file, so start git only for a file that can matter.
  const own = worktree && inside(worktree, project)
  const wanted = shared.length ? /hookspath|include|worktree/i : /hookspath|include/i
  for (const file of files)
    if (own || wanted.test(readFileSync(file, 'latin1'))) values.push(...await settings.file(file, seen))
  const bases = [worktree ?? folder]
  for (const { key, value } of values) if (key === 'core.worktree') bases.push(from(folder, value))
  for (const { key, value } of values)
    if (key === 'core.hookspath') for (const base of bases) protection.protect(from(base, value), { flat: true })
}

// Data that the agents write in an account profile and do not load as settings.
// Sources: code.claude.com/docs/en/claude-directory ("Application data"), and
// codex-rs in github.com/openai/codex. An unknown name stays in the scan.
const accountData = {
  '.claude': ['backups', 'logs', 'statsig', 'jobs', 'daemon', 'child-logs', 'usage-data', 'feedback',
    'feedback-bundles', 'skills/.trash', 'plugins/.trash'],
  '.codex': ['worktrees'],
}

/**
 * The agents of the user load their account profile outside the sandbox. Follow the
 * links in it, but never open a file. Session state is not loaded as settings.
 */
function protectAccount(account, state, protection) {
  for (const lists of [state, accountData]) for (const [folder, names] of Object.entries(lists))
    for (const name of names) protection.skipped.add(join(real(join(account, folder)), name))
  for (const folder of ['.claude', '.codex', '.agents']) protection.protect(join(account, folder))
}

/**
 * Deny rules for everything that git or an agent outside the sandbox would load
 * from this project. The caller denies the names themselves. This adds the
 * places that settings, pointer files and links select.
 */
export async function projectRules(project, account, protectedNames, state, limit = scanLimit) {
  const names = new Set(protectedNames.map(name => name.toLowerCase()))
  const protection = new Protection(project, new Set([...names, '.git']), performance.now() + limit)
  try {
    const found = await scan(project, protection, names)
    const outer = above(project, account, names)
    const around = outer.root ? await scan(outer.root, protection, names, project) : { repos: [], agent: [] }
    for (const path of [...found.agent, ...outer.agent, ...around.agent]) protection.protect(path, { named: true })
    protectAccount(account, state, protection)
    const repos = [...outer.repos, ...found.repos, ...around.repos].filter(Boolean)
    if (repos.length) {
      const settings = new Settings(await findGit(), account, protection)
      const shared = await settings.shared()
      const next = repos.values()
      await Promise.all(Array.from({ length: 8 }, async () => {
        for (const repo of next) {
          protection.checkTime()
          await protectRepository(repo, settings, shared, protection, project)
        }
      }))
    }
    await protection.drain()
    await protection.hardLinks(found.files)
    return protection.finish()
  } catch (error) {
    throw error instanceof Refused ? error : new Refused('git-settings')
  }
}
