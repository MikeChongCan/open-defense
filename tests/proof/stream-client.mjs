// This fixed fixture has no destination other than the loopback test origin.
import https from 'node:https'

const proxy = new URL(process.env.HTTPS_PROXY)
if (proxy.hostname !== '127.0.0.1') process.exit(2)
const agent = new https.Agent({ proxyEnv: { HTTPS_PROXY: proxy.href, NO_PROXY: '' } })
const mode = process.argv[3]
const options = {
  host: 'localhost', port: Number(process.argv[2]), path: '/' + mode, agent,
  method: mode === 'ws' ? 'GET' : 'POST',
  headers: mode === 'ws'
    ? { Connection: 'Upgrade', Upgrade: 'websocket', 'Sec-WebSocket-Version': '13',
        'Sec-WebSocket-Key': 'dGhlIHNhbXBsZSBub25jZQ==' }
    : { 'X-Proof-Account': 'fake-account', 'Content-Type': 'text/plain' },
}
const request = https.request(options, response => {
  if (mode === 'ws') {
    console.log('upgrade-reply', response.statusCode)
    response.resume()
  } else if (response.statusCode === 200) {
    response.pipe(process.stdout)
  } else {
    console.error('Unexpected response status', response.statusCode)
    response.resume()
    process.exitCode = 1
  }
})
request.on('error', e => {
  console.error('Request stopped', e.code ?? e.name)
  process.exitCode = 1
})
request.once('upgrade', (_, socket) => {
  console.log('upgraded')
  socket.destroy()
})
request.end(mode === 'ws' ? undefined : 'synthetic-payload')
