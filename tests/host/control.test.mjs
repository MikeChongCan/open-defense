import assert from 'node:assert/strict'
import { Duplex } from 'node:stream'
import test from 'node:test'
import { Control } from '../../.build/test/srt-host/control.ts'
import { isAnswer } from '../../.build/test/srt-host/wire.ts'

function pair(timeout = 500) {
  const writes = []
  const socket = new Duplex({
    read() {},
    write(data, _, done) { writes.push(JSON.parse(data)); done() },
  })
  let lost = 0
  const control = new Control(socket, () => { lost++ }, timeout)
  return { control, writes, reply: data => socket.emit('data', data), socket, losses: () => lost }
}
const answer = (seq, decision) => JSON.stringify({ v: 1, seq, decision }) + '\n'

test('wire validator rejects missing fields, extra authority and invalid sequence numbers', () => {
  const valid = { v: 1, seq: 1, decision: 'deny' }
  assert.equal(isAnswer(valid), true)
  for (const invalid of [null, [], {}, { ...valid, role: 'desktop' }, { ...valid, v: 2 },
    { ...valid, seq: -1 }, { ...valid, seq: 0.5 }, { ...valid, seq: 2 ** 53 },
    { ...valid, seq: '1' }, { ...valid, decision: true }]) assert.equal(isAnswer(invalid), false)
})

test('coalesced and fragmented replies match only their own request', async () => {
  const pair1 = pair()
  const { control, writes, reply, losses } = pair1
  const a = control.ask('connect', 'example.test', 443)
  const b = control.ask('https', 'example.test', 443, 0, 'POST')
  assert.equal(writes[1].method, 'POST')
  assert.deepEqual(writes[0], { v: 1, seq: 1, kind: 'connect', host: 'example.test', port: 443, code: 0, method: '' })
  const data = answer(2, 'allow') + answer(1, 'deny')
  reply(data.slice(0, 12))
  reply(data.slice(12))
  assert.deepEqual(await Promise.all([a, b]), [false, true])
  assert.equal(losses(), 0)
  reply(answer(2, 'allow'))
  assert.equal(losses(), 1)
  assert.equal(await control.ask('ready'), false)
})

test('a missing decision closes the session and denies all waiting requests', async () => {
  const { control, losses } = pair(30)
  assert.deepEqual(await Promise.all([control.ask('ready'), control.ask('ping')]), [false, false])
  assert.equal(losses(), 1)
})

test('malformed, duplicate-field, unsolicited and truncated answers fail closed', async () => {
  for (const data of ['null\n', '{\n', 'x'.repeat(129), answer(2, 'allow'), answer(1, 'maybe'),
    '{"v":1,"seq":1,"decision":"deny","decision":"allow"}\n', '{"v":1,']) {
    const { control, reply, losses, socket } = pair()
    const pending = control.ask('ready')
    reply(data)
    socket.emit('end')
    assert.equal(await pending, false)
    assert.equal(losses(), 1)
  }
})

test('a burst waits for decisions, and heartbeats do not wait for the burst', async () => {
  const { control, writes, reply, losses } = pair()
  const hosts = Array.from({ length: 200 }, (_, i) => 'host-' + i + '.test')
  const burst = hosts.map(host => control.ask('connect', host, 443))
  assert.equal(writes.length, 16)
  const beat = control.ask('ping')
  assert.equal(writes.at(-1).kind, 'ping')
  // Allow only one host. Each answer must reach its own request.
  for (let i = 0; i < writes.length; i++) {
    assert.equal(writes[i].seq, i + 1)
    reply(answer(writes[i].seq, writes[i].host === 'host-150.test' || writes[i].kind === 'ping' ? 'allow' : 'deny'))
    assert.ok(writes.length - i - 1 <= 17)
  }
  assert.equal(await beat, true)
  assert.deepEqual(await Promise.all(burst), hosts.map(host => host === 'host-150.test'))
  assert.equal(writes.length, 201)
  assert.equal(losses(), 0)
})

test('requests above the limit are denied without a question, and the session continues', async () => {
  const { control, writes, reply, losses } = pair()
  const burst = Array.from({ length: 1100 }, () => control.ask('https', 'example.test', 443))
  assert.deepEqual(await Promise.all(burst.slice(16 + 1024)), Array(60).fill(false))
  assert.equal(losses(), 0)
  for (let i = 0; i < writes.length; i++) reply(answer(writes[i].seq, 'allow'))
  assert.deepEqual(await Promise.all(burst.slice(0, 1040)), Array(1040).fill(true))
  assert.equal(writes.length, 1040)
  assert.equal(losses(), 0)
})

test('losing the daemon denies requests that still wait for a turn', async () => {
  const { control, writes, socket, losses } = pair()
  const burst = Array.from({ length: 100 }, () => control.ask('http', 'example.test', 80))
  socket.emit('end')
  assert.deepEqual(await Promise.all(burst), Array(100).fill(false))
  assert.equal(writes.length, 16)
  assert.equal(losses(), 1)
})
