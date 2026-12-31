import { Socket } from 'node:net'
import { isAnswer, type Question } from './wire.ts'

type Pending = { resolve: (allowed: boolean) => void, timer: NodeJS.Timeout }
type Waiting = { question: Omit<Question, 'seq'>, resolve: (allowed: boolean) => void }

// The daemon answers in order. Keep a few requests on the wire, so that a
// heartbeat is answered in time. The others wait here for a decision.
const active = 16
const waiting = 1024
const requests = new Set(['connect', 'http', 'https'])

// One inherited stream per session. A stale answer cannot allow a different request.
export class Control {
  private channel: Socket
  private pending = new Map<number, Pending>()
  private queue: Waiting[] = []
  private sequence = 0
  private partial = ''
  private stopped = false
  private lost: () => void
  private timeout: number

  constructor(channel: Socket, lost: () => void, timeout = 3000) {
    this.channel = channel
    this.lost = lost
    this.timeout = timeout
    channel.setEncoding('utf8')
    channel.on('data', data => this.receive(String(data)))
    channel.on('end', () => this.close())
    channel.on('error', () => this.close())
    channel.on('close', () => this.close())
  }

  ask(kind: string, host = '', port = 0, code = 0, method = ''): Promise<boolean> {
    if (this.stopped) return Promise.resolve(false)
    const question = { v: 1, kind, host, port, code, method }
    return new Promise(resolve => {
      // Session messages are few and sequential. They never wait for requests.
      if (!requests.has(kind) || this.pending.size < active) this.send({ question, resolve })
      else if (this.queue.length < waiting) this.queue.push({ question, resolve })
      // Too many requests at once. Deny this one and keep the session.
      else resolve(false)
    })
  }

  private send({ question, resolve }: Waiting) {
    const seq = ++this.sequence
    const timer = setTimeout(() => this.close(), this.timeout)
    this.pending.set(seq, { resolve, timer })
    const { v, kind, host, port, code, method } = question
    this.channel.write(JSON.stringify({ v, seq, kind, host, port, code, method } satisfies Question) + '\n')
  }

  private receive(data: string) {
    this.partial += data
    while (!this.stopped) {
      const end = this.partial.indexOf('\n')
      if (end > 128 || (end === -1 && this.partial.length > 128)) return this.close()
      if (end === -1) return
      const line = this.partial.slice(0, end)
      this.partial = this.partial.slice(end + 1)
      let reply: unknown
      try { reply = JSON.parse(line) } catch { return this.close() }
      if (!isAnswer(reply) || JSON.stringify(reply) !== line ||
          !['allow', 'deny'].includes(reply.decision)) return this.close()
      const pending = this.pending.get(reply.seq)
      if (!pending) return this.close()
      clearTimeout(pending.timer)
      this.pending.delete(reply.seq)
      pending.resolve(reply.decision === 'allow')
      while (this.pending.size < active && this.queue.length) this.send(this.queue.shift()!)
    }
  }

  close(finished = false) {
    if (this.stopped) return
    this.stopped = true
    this.channel.destroy()
    for (const { resolve, timer } of this.pending.values()) {
      clearTimeout(timer)
      resolve(false)
    }
    this.pending.clear()
    for (const { resolve } of this.queue.splice(0)) resolve(false)
    if (!finished) this.lost()
  }
}
