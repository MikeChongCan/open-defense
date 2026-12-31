import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { accessSync, constants, realpathSync, statSync } from 'node:fs'
import { userInfo } from 'node:os'
import { join, relative, isAbsolute } from 'node:path'
import { generateCa, SandboxManager as srt } from '@anthropic-ai/sandbox-runtime'

const system = [
  '/System/Library', '/usr/bin', '/usr/lib', '/usr/libexec', '/usr/share', '/bin',
  '/Library/Developer/CommandLineTools', '/dev/null', '/dev/zero', '/dev/urandom',
  '/dev/random', '/dev/fd', '/private/etc/hosts', '/private/etc/ssl',
  '/private/etc/services', '/private/etc/resolv.conf', '/private/etc/protocols', '/private/var/select/sh',
]
// A deny inside a project cannot protect an ancestor selected as the project.
const privateFolders = new Set(['.claude', '.agents', '.codex', '.git', '.ssh', 'keychains'])
const protectedNames = ['.git/hooks', '.git/config', '.claude', '.agents', '.codex',
  '.mcp.json', '.claude.json', 'AGENTS.md', 'CLAUDE.md']
const literal = path => ({ path, literal: true })
const quote = text => "'" + text.replaceAll("'", "'\\''") + "'"
const inside = (base, child) => {
  const rel = relative(base.normalize('NFD').toLowerCase(), child.normalize('NFD').toLowerCase())
  return rel !== '..' && !rel.startsWith('../') && !isAbsolute(rel)
}

export class InvalidProject extends Error {}

export function profile({ project, home, executable, guard, state }, filterRequest) {
  // The helper and agent both have a private HOME. Resolve the account's
  // login directory from the OS without opening a Keychain or reading items.
  const login = join(userInfo().homedir, 'Library/Keychains')
  const keychains = [login, join(home, 'Library/Keychains')].map(literal)
  for (const path of [project, home, executable, guard]) {
    if (!isAbsolute(path) || path === '/' || realpathSync(path) !== path || /[\0-\x1f*?[\]]/.test(path))
      throw new InvalidProject('Use separate, canonical paths without control or glob characters')
  }
  if (project.split('/').some(part => privateFolders.has(part.toLowerCase())) ||
      [project, home, executable].some(path => inside(path, login) || inside(login, path)))
    throw new InvalidProject('An agent settings or key folder cannot be a project')
  if (!statSync(project).isDirectory() || !statSync(home).isDirectory() ||
      !statSync(executable).isFile() || inside(project, home) || inside(home, project) ||
      inside(project, guard) || inside(home, guard) || inside(guard, project) ||
      inside(project, executable) || inside(home, executable) ||
      (state && (inside(project, state) || inside(state, project))))
    throw new InvalidProject('Project, private home, executable and guard must be separate')
  // Pinned srt accepts the in-memory PEM pair directly. Its default generator
  // persists a key. Do not pass this object through the file config parser.
  const { certPem, keyPem } = generateCa()
  const denyWrite = ['/private/tmp/claude', '/tmp/claude', guard, executable].map(literal)
  for (const name of protectedNames) {
    denyWrite.push(literal(join(project, name)), join(project, '**', name), join(project, '**', name, '**'))
  }
  return {
    filesystem: {
      denyRead: ['/', ...keychains],
      allowRead: [...system, project, home, executable].map(literal),
      allowWrite: [project, home].map(literal),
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
}

export function agentEnv(home) {
  return {
    PATH: '/usr/bin:/bin:/usr/sbin:/sbin',
    HOME: home, CFFIXED_USER_HOME: home, XDG_CONFIG_HOME: join(home, '.config'),
    XDG_CACHE_HOME: join(home, '.cache'), CODEX_HOME: join(home, '.codex'),
    CLAUDE_CONFIG_DIR: join(home, '.claude'), TMPDIR: join(home, 'tmp'),
    SHELL: '/bin/sh', TERM: 'xterm-256color', LANG: 'en_US.UTF-8',
  }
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
  const config = profile(paths, filter)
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
  const verifyWrapper = wrapped => {
    if (!wrapped.includes('/usr/bin/sandbox-exec') ||
        (maskedLogin && wrapped.includes(process.env[maskedLogin.name])))
      throw new Error('Sandbox wrapper unavailable')
  }
  try {
    await srt.initialize(config, ask, false)
    const ca = srt.getMitmCA()
    if (!srt.isSandboxingEnabled() || !await srt.waitForNetworkInitialization() ||
        !srt.getProxyPort() || !ca || ca.keyPath || ca.ephemeral || !ca.trustBundlePath)
      throw new Error('Sandbox or session certificate unavailable')
    // The helper file is public test data. It must be readable here and
    // inaccessible in both the preflight and the actual agent invocation.
    const marker = join(paths.guard, 'srt-host', 'host.ts')
    accessSync(marker, constants.R_OK)
    const gate = 'if ( : < ' + quote(marker) + ' ) 2>/dev/null; then exit 125; fi\n' +
      '[ -n "$HTTPS_PROXY" ] && [ -n "$NODE_EXTRA_CA_CERTS" ] || exit 125\n'
    const localProof = maskedLogin?.port ? 'unset NO_PROXY no_proxy\n' : ''
    const command = gate + numericProxy + localProof + 'exec ' + [paths.executable, ...args].map(quote).join(' ')
    const wrapped = await srt.wrapWithSandbox(command, '/bin/sh', undefined, undefined,
      { commandId: 'agent', commandText: 'agent' })
    verifyWrapper(wrapped)
    if (wrapped === command) throw new Error('Sandbox wrapper unavailable')
    return {
      async check() {
        const check = await srt.wrapWithSandbox(gate + 'exec /usr/bin/true', '/bin/sh', undefined,
          undefined, { commandId: 'preflight', commandText: 'preflight' })
        verifyWrapper(check)
        const child = spawn('/bin/sh', ['-c', 'exec ' + check], {
          cwd: paths.project, env: agentEnv(paths.home), stdio: 'ignore', timeout: 5000, killSignal: 'SIGKILL',
        })
        const [status] = await once(child, 'exit')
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
