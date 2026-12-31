import { once } from 'node:events'
import { fstatSync, statSync } from 'node:fs'
import { Socket } from 'node:net'
import { Control } from './control.ts'
import { Refused } from './names.mjs'
import { prepare } from './sandbox.mjs'

// The daemon makes the helper the leader of a new group. On control loss
// stop the whole group, even if a child is blocked or ignoring signals.
function stop(): never {
  try { process.kill(-process.pid, 'SIGKILL') } finally { process.exit(1) }
}
for (const event of ['uncaughtException', 'unhandledRejection', 'SIGTERM', 'SIGHUP']) {
  process.on(event, stop)
}
// The helper leads the terminal's foreground group, so that the agent stays in
// the group that is stopped at the end. The keys Ctrl-C and Ctrl-\ are for the agent.
for (const event of ['SIGINT', 'SIGQUIT', 'SIGTSTP']) process.on(event, () => {})
process.kill(-process.pid, 0)
const daemon = new Control(new Socket({ fd: 3, readable: true, writable: true }), stop)
const [project, home, executable, guard, state, terminal] = process.argv.slice(2)
const timer = setInterval(async () => { if (!await daemon.ask('ping')) stop() }, 2000)

let code = 125
let outcome = 'exit'
try {
  if (terminal && fstatSync(4).rdev !== statSync(terminal).rdev) throw new Error('Wrong terminal')
  const sandbox = await prepare({ project, home, executable, guard, state, terminal }, [],
    async ({ host, port }) => daemon.ask('connect', host, port),
    async (request, info) => {
      const target = info?.target
      if (!target || !['http', 'https'].includes(info.scheme) || info.requestTargetIsAmbiguous)
        return { action: 'deny' }
      const allowed = await daemon.ask(info.scheme, target.host, target.port, 0, request.method)
      return { action: allowed ? 'allow' : 'deny' }
    })
  try {
    await sandbox.check()
    if (!await daemon.ask('ready')) stop()
    // Descriptor 4 is the private PTY slave. Never inherit helper descriptors.
    const agent = sandbox.start([4, 4, 4])
    const ended = once(agent, 'exit')
    await once(agent, 'spawn')
    if (!await daemon.ask('started')) stop()
    const [status] = await ended
    code = status ?? 128
  } finally {
    await sandbox.close()
  }
} catch (error) {
  if (error instanceof Refused) outcome = error.outcome
  // Errors from srt may contain a URL, an environment value or a command.
  // Send a fixed diagnostic only. Never run the unwrapped command.
  code = 125
}
clearInterval(timer)
await daemon.ask(outcome, '', 0, code)
daemon.close(true)
process.exit(code)
