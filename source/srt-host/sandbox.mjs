import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { accessSync, constants, realpathSync, statSync } from 'node:fs'
import { userInfo } from 'node:os'
import { join, isAbsolute } from 'node:path'
import { generateCa, SandboxManager as srt } from '@anthropic-ai/sandbox-runtime'
import { accountHome } from './account.mjs'
import { projectRules } from './git.mjs'
import { anywhere, below, claudeFolder, inside, literal, pathFilters, Refused } from './names.mjs'
import { installTools } from './tools.mjs'

const system = [
  '/System/Library', '/usr/bin', '/usr/lib', '/usr/libexec', '/usr/share', '/bin',
  '/Library/Developer/CommandLineTools', '/dev/null', '/dev/zero', '/dev/urandom',
  '/dev/random', '/dev/fd', '/private/etc/hosts', '/private/etc/ssl',
  '/private/etc/services', '/private/etc/resolv.conf', '/private/etc/protocols', '/private/var/select/sh',
]
// A deny inside a project cannot protect an ancestor selected as the project.
const privateFolders = new Set(['.claude', '.agents', '.codex', '.git', '.ssh', 'keychains', '.open-defense'])
export const protectedNames = ['.claude', '.agents', '.codex', '.husky', '.open-defense',
  '.claude-plugin', '.codex-plugin', '.cursor-plugin', '.worktreeinclude', '.mcp.json', '.claude.json',
  'AGENTS.md', 'AGENTS.override.md', 'CLAUDE.md', 'CLAUDE.local.md']
// The agent can change only this state in its private home. Settings, hooks,
// skills, plugins, MCP servers and instructions are not on the list.
export const writableState = {
  '.': ['tmp', '.cache'],
  '.claude': ['projects', 'tasks', 'todos', 'plans', 'file-history', 'session-env', 'sessions',
    'shell-snapshots', 'paste-cache', 'image-cache', 'uploads', 'debug', 'cache',
    'history.jsonl', 'stats-cache.json', '.credentials.json*'],
  '.codex': ['sessions', 'archived_sessions', 'log', 'shell_snapshots', 'tmp', 'cache', 'sqlite',
    'history.jsonl', 'session_index.jsonl', 'models_cache.json', 'version.json', 'installation_id',
    'auth.json', 'auth.lock', '.auth-*'],
}
const quote = text => "'" + text.replaceAll("'", "'\\''") + "'"

class InvalidProject extends Refused {
  constructor() { super('invalid-project') }
}

export async function profile({ project, home, executable, guard, state, terminal }, filterRequest) {
  // The helper and agent both have a private HOME. Resolve the account's
  // login directory from the OS without opening a Keychain or reading items.
  const login = join(userInfo().homedir, 'Library/Keychains')
  // The test form has another account home. It adds a rule and replaces none.
  const profiles = realpathSync(accountHome())
  const keychains = [...new Set([login, join(profiles, 'Library/Keychains'), join(home, 'Library/Keychains')])].map(literal)
  for (const path of [project, home, executable, guard]) {
    if (!isAbsolute(path) || path === '/' || realpathSync(path) !== path || /[\0-\x1f*?[\]]/.test(path))
      throw new InvalidProject()
  }
  if (project.split('/').some(part => privateFolders.has(part.toLowerCase())) ||
      [project, home, executable].some(path => inside(path, login) || inside(login, path)))
    throw new InvalidProject()
  if (!statSync(project).isDirectory() || !statSync(home).isDirectory() ||
      !statSync(executable).isFile() || inside(project, home) || inside(home, project) ||
      inside(project, guard) || inside(home, guard) || inside(guard, project) ||
      inside(project, executable) || inside(home, executable) ||
      (state && (inside(project, state) || inside(state, project))))
    throw new InvalidProject()
  // Pinned srt accepts the in-memory PEM pair directly. Its default generator
  // persists a key. Do not pass this object through the file config parser.
  const { certPem, keyPem } = generateCa()
  const denyWrite = ['/private/tmp/claude', '/tmp/claude', guard, executable].map(literal)
  // Git outside the sandbox runs programs that a repository's settings name. A
  // folder needs a .git entry or a HEAD file before git loads its settings.
  // extendProfile denies HEAD. A repository built in the private home could be
  // moved into the project, so both rules cover the home too.
  // It also denies .claude, except for the checkouts in .claude/worktrees.
  for (const name of ['.git', ...protectedNames])
    if (name !== '.claude') denyWrite.push(...anywhere(project, name))
  const fixed = await projectRules(project, profiles, protectedNames, writableState)
  denyWrite.push(...anywhere(home, '.git'), ...fixed.missing)
  const writable = Object.entries(writableState).flatMap(([folder, names]) =>
    names.map(name => name.includes('*') ? join(home, folder, name) : literal(join(home, folder, name))))
  // /dev/tty is the session's own terminal. No terminal can be opened by name.
  const tty = terminal ? [literal('/dev/tty')] : []
  const config = {
    filesystem: {
      denyRead: ['/', ...keychains],
      allowRead: [...[...system, project, home, executable].map(literal), ...tty],
      allowWrite: [literal(project), ...writable, ...tty],
      denyWrite: [...denyWrite, ...keychains],
      allowGitConfig: false,
    },
    network: {
      allowedDomains: [], deniedDomains: [], allowUnixSockets: [], allowAllUnixSockets: false,
      allowLocalBinding: false, requireHostMatch: true, refuseOpaqueTunnels: true,
      ambiguousRequestTarget: 'refuse', filterRequest,
      tlsTerminate: { caCertPem: certPem, caKeyPem: keyPem },
    },
    allowPty: false, allowAppleEvents: false, enableWeakerNetworkIsolation: false,
    enableWeakerNestedSandbox: false,
  }
  return { config, fixed }
}

export function agentEnv(home) {
  return {
    PATH: join(home, 'bin') + ':/usr/bin:/bin:/usr/sbin:/sbin',
    HOME: home, CFFIXED_USER_HOME: home, XDG_CONFIG_HOME: join(home, '.config'),
    XDG_CACHE_HOME: join(home, '.cache'), CODEX_HOME: join(home, '.codex'),
    CODEX_SQLITE_HOME: join(home, '.codex/sqlite'), CLAUDE_CONFIG_DIR: join(home, '.claude'), TMPDIR: join(home, 'tmp'),
    SHELL: '/bin/sh', TERM: 'xterm-256color', LANG: 'en_US.UTF-8',
  }
}

const profileStart = "/usr/bin/sandbox-exec -p '"
const profileEnd = "' /bin/sh -c "
const profileForm = /^\(version 1\)\n\(deny default \(with message "[^"]*"\)\)\n[^]*\n\(allow file-ioctl \(literal "\/dev\/tty"\)\)\n[^]*\)$/

/**
 * Add the rules that srt has no setting for. Refuse any other profile form.
 * - Cloning a folder copies a .git or HEAD without a check on the names in it.
 * - `fixed` places are closed, and their parent folders cannot be moved or replaced.
 * - Each .claude folder is closed, but not the checkouts in its worktrees folder.
 * - A HEAD file or link makes a folder a repository. Nothing with that name can be
 *   created. An existing folder with that name stays writable.
 * - Terminal control is for one device. srt can only allow every terminal of the user.
 */
export function extendProfile(wrapped, { project, home, terminal }, fixed) {
  const [before, rest, ...more] = wrapped.split(profileStart)
  const end = rest?.indexOf(profileEnd) ?? -1
  // srt writes a single quote inside a quoted argument as '"'"'. A folder name with
  // the text of the start or end marker makes the form ambiguous. Give the reason.
  if (rest?.slice(0, Math.max(end, 0)).endsWith(`'"'"`) || [project, home].some(path => path.includes(profileStart)))
    throw new Refused('unsupported-path')
  const profile = rest?.slice(0, end).replaceAll(`'"'"'`, "'")
  if (end === -1 || more.length || !profileForm.test(profile)) throw new Error('Unexpected sandbox profile')
  // Folder names appear only in strings. Check the rules without them.
  const strings = profile.match(/"(\\.|[^"\\])*"/g)
  const rules = profile.replace(/"(\\.|[^"\\])*"/g, '""')
  if (/pseudo-tty|file-clone/.test(rules) || strings.some(text => /^"\^?\/dev\/(ttys|ptmx)/.test(text)) ||
      (terminal && !/^\/dev\/ttys[0-9]{3,4}$/.test(terminal)))
    throw new Error('Unexpected sandbox profile')
  const heads = '(require-any ' + [project, home].map(folder =>
    '(regex ' + JSON.stringify(below(folder) + '[hH][eE][aA][dD]$') + ')').join(' ') + ')'
  const added = ['(deny file-clone (vnode-type DIRECTORY))',
    '(deny file-write* file-write-create file-write-unlink (regex ' + JSON.stringify(claudeFolder(project)) + '))',
    '(deny file-write-create ' + heads + ')',
    '(deny file-write* (require-all ' + heads + ' (require-not (vnode-type DIRECTORY))))']
  if (fixed.places.length) added.push(
    '(deny file-write* file-write-create file-write-unlink ' + pathFilters(project, fixed.places, '(/.*)?') + ')')
  if (fixed.pins.length) added.push(
    '(deny file-write-create file-write-unlink ' + pathFilters(project, fixed.pins, '') + ')')
  if (terminal) added.push('(allow file-ioctl (literal "' + terminal + '"))')
  return before + profileStart + [profile, ...added].join('\n').replaceAll("'", `'"'"'`) + rest.slice(end)
}

// srt injects its per-session proxy URLs after env setup. Change only the
// loopback host inside the sandbox. Keep generated authentication out of JS logs.
const proxyVars = ['HTTPS_PROXY', 'HTTP_PROXY', 'ALL_PROXY', 'https_proxy', 'http_proxy', 'all_proxy']
const numericProxy = proxyVars.map(name =>
  'case "$' + name + '" in *localhost:*) export ' + name +
  '="${' + name + '%localhost:*}127.0.0.1:${' + name + '##*:}" ;; esac'
).join('\n') + '\n'

export async function prepare(paths, args, ask, filter, maskedLogin) {
  if (process.platform !== 'darwin' || process.arch !== 'arm64' || process.versions.node !== '24.24.0' ||
      !srt.isSupportedPlatform() || process.env.SANDBOX_RUNTIME)
    throw new Error('Unsupported sandbox environment')
  process.chdir(paths.project)
  process.env.CLAUDE_CODE_TMPDIR = join(paths.home, 'tmp')
  const { config, fixed } = await profile(paths, filter)
  installTools(paths.home)
  const env = agentEnv(paths.home)
  // An explicit, single TLS host is mandatory. The daemon does not yet
  // provision credentials. Only the synthetic proof supplies a login.
  if (maskedLogin) {
    const { name, host } = maskedLogin
    if (!['CLAUDE_CODE_OAUTH_TOKEN', 'CODEX_API_KEY', 'OPENAI_API_KEY'].includes(name) ||
        host !== 'localhost' || !process.env[name]?.startsWith('OD-SYNTHETIC-'))
      throw new Error('No synthetic login available')
    config.credentials = {
      envVars: [{ name, mode: 'mask', injectHosts: [host] }],
      allowPlaintextInject: false,
    }
    if (maskedLogin.port !== undefined) {
      const port = maskedLogin.port
      if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('No QA origin')
      if (name === 'CLAUDE_CODE_OAUTH_TOKEN') env.ANTHROPIC_BASE_URL = 'https://localhost:' + port
    }
  }
  const wrap = async (command, name) => {
    const wrapped = await srt.wrapWithSandbox(command, '/bin/sh', undefined, undefined,
      { commandId: name, commandText: name })
    if (wrapped === command || !wrapped.includes('/usr/bin/sandbox-exec') ||
        (maskedLogin && wrapped.includes(process.env[maskedLogin.name])))
      throw new Error('Sandbox wrapper unavailable')
    const extended = extendProfile(wrapped, paths, fixed)
    // The profile is an argument, and macOS limits all arguments to 1 MiB.
    if (Buffer.byteLength(extended) > 900000) throw new Refused('too-many-links')
    return extended
  }
  try {
    await srt.initialize(config, ask, false)
    const ca = srt.getMitmCA()
    if (!srt.isSandboxingEnabled() || !await srt.waitForNetworkInitialization() ||
        !srt.getProxyPort() || !ca || ca.keyPath || ca.ephemeral || !ca.trustBundlePath)
      throw new Error('Sandbox or session certificate unavailable')
    // The helper file is public test data. It must be readable here and
    // inaccessible in both the preflight and the actual agent invocation.
    const marker = join(import.meta.dirname, 'host.ts')
    accessSync(marker, constants.R_OK)
    const gate = 'if ( : < ' + quote(marker) + ' ) 2>/dev/null; then exit 125; fi\n' +
      '[ -n "$HTTPS_PROXY" ] && [ -n "$NODE_EXTRA_CA_CERTS" ] || exit 125\n'
    const localProof = maskedLogin?.port ? 'unset NO_PROXY no_proxy\n' : ''
    const command = gate + numericProxy + localProof + 'exec ' + [paths.executable, ...args].map(quote).join(' ')
    const wrapped = await wrap(command, 'agent')
    return {
      async check() {
        const check = await wrap(gate + 'exec /usr/bin/true', 'preflight')
        const child = spawn('/bin/sh', ['-c', 'exec ' + check], {
          cwd: paths.project, env: agentEnv(paths.home), stdio: 'ignore', timeout: 5000, killSignal: 'SIGKILL',
        })
        const [status, signal] = await once(child, 'exit')
        if (signal) throw new Refused('sandbox-slow')
        if (status !== 0) throw new Error('Sandbox startup failed')
      },
      start: (stdio = 'pipe') => spawn('/bin/sh', ['-c', 'exec ' + wrapped], {
        cwd: paths.project, env, stdio, detached: Boolean(maskedLogin?.port),
      }),
      close: () => srt.reset(),
    }
  } catch (error) {
    await srt.reset()
    throw error
  }
}
