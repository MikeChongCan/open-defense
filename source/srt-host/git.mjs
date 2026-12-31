import { execFile } from 'node:child_process'
import { closeSync, constants, openSync, readdirSync, readSync, realpathSync } from 'node:fs'
import { dirname, isAbsolute, join, resolve } from 'node:path'
import { setImmediate as pause } from 'node:timers/promises'
import { promisify } from 'node:util'
import { fixed, inside, present } from './names.mjs'

export class GitUnreadable extends Error {}

const run = promisify(execFile)

/** Read a small file without following a final link or waiting on a pipe. */
function head(path) {
  const fd = openSync(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK)
  try {
    const data = Buffer.alloc(4096)
    return data.toString('utf8', 0, readSync(fd, data, 0, data.length, 0))
  } finally { closeSync(fd) }
}

/** Git accepts a repository only if HEAD is a link, a ref or an object name. */
function isHead(folder, entry) {
  if (entry.isSymbolicLink()) return true
  return entry.isFile() && /^(ref:|[0-9a-f]{40})/i.test(head(join(folder, entry.name)))
}

function real(path) {
  try { return realpathSync.native(path) } catch { return path }
}

/** The repository and shared folders that a .git file, folder or link selects. */
function repository(entry, worktree) {
  let folder = entry
  if (worktree) {
    const stat = present(real(entry))
    if (stat?.isFile()) {
      const target = head(real(entry)).match(/^gitdir: ([^\r\n]+)/)?.[1]
      if (!target) return
      folder = resolve(worktree, target)
    }
  }
  const pointer = join(folder, 'commondir')
  const common = present(pointer) ? resolve(real(folder), head(real(pointer)).trim()) : folder
  return { folder, common, worktree }
}

/** Find each repository below the project, and the one that contains it. */
async function repositories(project, linked) {
  const found = []
  const folders = [project]
  for (let count = 0; folders.length; count++) {
    if (count % 500 === 499) await pause()
    const folder = folders.pop()
    for (const entry of readdirSync(folder, { withFileTypes: true })) {
      const name = entry.name.toLowerCase()
      const path = join(folder, entry.name)
      if (name === '.git') found.push(repository(path, folder))
      else if (name === 'head' && isHead(folder, entry)) found.push(repository(folder))
      else if (entry.isDirectory()) folders.push(path)
      else if (entry.isSymbolicLink() && linked.has(name)) found.push({ link: path })
    }
  }
  for (let folder = dirname(project); folder !== '/'; folder = dirname(folder)) {
    if (!present(join(folder, '.git'))) continue
    found.push(repository(join(folder, '.git'), folder))
    break
  }
  return found.filter(Boolean)
}

// Do not use the /usr/bin/git shim. It opens an installer window if the
// developer tools are missing. No program or folder comes from the project.
async function findGit() {
  const developer = await run('/usr/bin/xcode-select', ['-p'], { cwd: '/', env: {}, timeout: 5000 })
    .then(result => [result.stdout.trim()], () => [])
  const programs = [...developer, '/Library/Developer/CommandLineTools'].map(path => join(path, 'usr/bin/git'))
  const git = [...programs, '/opt/homebrew/bin/git'].find(path => isAbsolute(path) && present(path))
  if (!git) throw new GitUnreadable('No git program')
  return git
}

/** `git config --list` only parses files. It starts no hook, filter or monitor. */
async function settings(git, account, args) {
  const { stdout } = await run(git, [...args, '--list', '--includes', '--show-origin', '-z'], {
    cwd: '/', timeout: 5000, maxBuffer: 4 << 20,
    env: { HOME: account, PATH: '/usr/bin:/bin', GIT_OPTIONAL_LOCKS: '0', GIT_TERMINAL_PROMPT: '0' },
  })
  const fields = stdout.split('\0')
  const values = []
  for (let i = 0; i + 1 < fields.length; i += 2) {
    const split = fields[i + 1].indexOf('\n')
    if (split === -1) continue
    values.push({ origin: fields[i].replace(/^file:/, ''), key: fields[i + 1].slice(0, split).toLowerCase(),
      value: fields[i + 1].slice(split + 1).replace(/^~(?=\/)/, account) })
  }
  return values
}

/** The settings files that git reads, and the hook folders they select. */
function selected({ folder, worktree }, values) {
  const bases = worktree ? [worktree] : [folder]
  for (const { key, value } of values) if (key === 'core.worktree') bases.push(resolve(folder, value))
  return values.flatMap(({ origin, key, value }) => {
    const paths = isAbsolute(origin) ? [resolve(origin)] : []
    if (key === 'core.hookspath') paths.push(...bases.map(base => resolve(base, value)))
    if (/^include(if\..*)?\.path$/s.test(key)) paths.push(resolve(dirname(origin), value))
    return paths
  })
}

/**
 * Deny rules for everything that git outside the sandbox would load from this
 * project. The caller denies each .git and HEAD by name. This adds the places
 * that settings and pointer files select. An unreadable setting stops the start.
 */
export async function gitRules(project, account, names) {
  try {
    const found = await repositories(project, new Set(names.map(name => name.toLowerCase())))
    const paths = found.filter(item => item.link).map(item => item.link)
    const repos = found.filter(item => !item.link)
    const git = repos.length ? await findGit() : ''
    for (const repo of repos) {
      paths.push(repo.folder, repo.common)
      if (!present(real(repo.folder))) continue
      const files = [join(repo.common, 'config'), join(repo.folder, 'config.worktree')].filter(present)
      // A newer repository format can stop this git. Then read each file alone.
      const values = await settings(git, account, ['--git-dir=' + repo.folder, 'config']).catch(async () =>
        (await Promise.all([['--global'], ...files.map(file => ['--file', file])]
          .map(args => settings(git, account, ['config', ...args])
            .catch(error => { if (args[0] === '--global') return []; throw error })))).flat())
      paths.push(...selected(repo, values))
    }
    const parts = [...new Set(paths)].filter(path => inside(project, path) || inside(project, real(path)))
    const rules = parts.flatMap(path => [...fixed(project, path), ...fixed(project, real(path))])
    return [...new Map(rules.map(rule => [JSON.stringify(rule), rule])).values()]
  } catch {
    throw new GitUnreadable('Git settings unavailable')
  }
}
