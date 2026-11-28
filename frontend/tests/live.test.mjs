import assert from 'node:assert/strict'
import test from 'node:test'
import { startLiveCapture } from '../src/audio/live.ts'

function fixture(t, failSecond = false) {
  const tracks = [], worklets = [], sockets = [], errors = []
  t.mock.method(globalThis, 'setTimeout', () => 1)
  t.mock.method(globalThis, 'clearTimeout', () => {})
  t.mock.method(globalThis, 'setInterval', () => 1)
  t.mock.method(globalThis, 'clearInterval', () => {})
  const mock = (key, value) => {
    const original = Object.getOwnPropertyDescriptor(globalThis, key)
    Object.defineProperty(globalThis, key, { configurable: true, value })
    t.after(() => original ? Object.defineProperty(globalThis, key, original) : delete globalThis[key])
  }
  mock('navigator', { mediaDevices: { async getUserMedia(options) {
    const id = options.audio.deviceId.exact
    if (failSecond && tracks.length) throw Error('Unavailable')
    const track = { stopped: false, stop() { this.stopped = true }, getSettings: () => ({ deviceId: id }), addEventListener() {} }
    tracks.push(track)
    return { getTracks: () => [track], getAudioTracks: () => [track] }
  } } })
  mock('location', { href: 'http://localhost:5173' })
  mock('AudioContext', class {
    sampleRate = 16000
    state = 'suspended'
    destination = {}
    audioWorklet = { addModule: async () => {} }
    async suspend() {}
    async resume() { this.state = 'running' }
    async close() { this.state = 'closed' }
    createGain() { return { gain: {}, connect() {} } }
    createMediaStreamSource() { return { connect() {} } }
  })
  mock('AudioWorkletNode', class {
    constructor() { worklets.push(this) }
    port = { postMessage: () => {} }
    connect() {}
    emit(data) { this.port.onmessage({ data }) }
  })
  mock('WebSocket', class {
    static OPEN = 1
    static CLOSING = 2
    readyState = 1
    sent = []
    constructor() { sockets.push(this) }
    send(data) { this.sent.push(JSON.parse(data)) }
    close() { this.readyState = 3 }
    receive(frame) { this.onmessage({ data: JSON.stringify(frame) }) }
  })
  const options = { callId: 'test', token: 'test', devices: { caller: 'c', dispatcher: 'd' }, onSnapshot() {}, onError: message => errors.push(message) }
  return { tracks, worklets, sockets, errors, options }
}

test('two independent channels and end only after both are stopped and acknowledged', async t => {
  const { tracks, worklets, sockets, options, errors } = fixture(t)
  const capture = await startLiveCapture(options)
  const socket = sockets[0]
  socket.onopen()
  socket.receive({ type: 'call.ready', next_seq: { caller: 0, dispatcher: 0 } })
  socket.receive({ type: 'call.snapshot', data: { speech_status: 'open', call: { status: 'active' } } })
  worklets[0].emit({ pcm: new ArrayBuffer(8000) })
  worklets[1].emit({ pcm: new ArrayBuffer(8000) })
  worklets[0].emit({ pcm: new ArrayBuffer(8000) })
  assert.equal(socket.sent.at(-1).data.speaker, 'caller')
  socket.receive({ type: 'audio.ack', speaker: 'caller', seq: 0, next_seq: 1 })
  assert.equal(socket.sent.at(-1).data.speaker, 'dispatcher')
  assert.equal(socket.sent.at(-1).data.seq, 0)
  assert.equal(socket.sent.at(-1).data.start_ms, 0)
  socket.receive({ type: 'audio.ack', speaker: 'dispatcher', seq: 0, next_seq: 1 })
  assert.equal(socket.sent.at(-1).data.seq, 1)
  assert.equal(socket.sent.at(-1).data.start_ms, 250)
  capture.stop()
  worklets[0].emit({ stopped: true })
  assert(!tracks[0].stopped)
  worklets[1].emit({ stopped: true })
  assert(tracks.every(track => track.stopped))
  assert.equal(socket.sent.at(-1).type, 'audio.chunk')
  socket.receive({ type: 'audio.ack', speaker: 'caller', seq: 1, next_seq: 2 })
  assert.equal(socket.sent.at(-1).type, 'audio.end')
  assert.deepEqual(errors, [])
  capture.dispose()
})

test('same device rejected without requesting audio', async t => {
  const { tracks, options } = fixture(t)
  options.devices.dispatcher = options.devices.caller
  await assert.rejects(startLiveCapture(options), /два разных/)
  assert.equal(tracks.length, 0)
})

test('first microphone released when second fails', async t => {
  const { tracks, options } = fixture(t, true)
  await assert.rejects(startLiveCapture(options), /Unavailable/)
  assert.equal(tracks.length, 1)
  assert(tracks[0].stopped)
})

test('replay shares acknowledgements and never opens microphones', async t => {
  const { tracks, sockets, options } = fixture(t)
  delete options.devices
  options.replay = { caller: new ArrayBuffer(640), dispatcher: new ArrayBuffer(640) }
  const capture = await startLiveCapture(options)
  const socket = sockets[0]
  socket.receive({ type: 'call.ready', next_seq: { caller: 0, dispatcher: 0 } })
  socket.receive({ type: 'call.snapshot', data: { speech_status: 'open', call: { status: 'active' } } })
  assert.equal(tracks.length, 0)
  assert.equal(socket.sent.at(-1).data.speaker, 'caller')
  socket.receive({ type: 'audio.ack', speaker: 'caller', seq: 0, next_seq: 1 })
  assert.equal(socket.sent.at(-1).data.speaker, 'dispatcher')
  capture.stop()
  socket.receive({ type: 'audio.ack', speaker: 'dispatcher', seq: 0, next_seq: 1 })
  assert.equal(socket.sent.at(-1).type, 'audio.end')
  capture.dispose()
})

test('one microphone check sends only caller and ends after its ACK', async t => {
  const { tracks, worklets, sockets, options } = fixture(t)
  delete options.devices
  options.callerOnly = 'c'
  const capture = await startLiveCapture(options)
  const socket = sockets[0]
  socket.receive({ type: 'call.ready', next_seq: { caller: 0, dispatcher: 0 } })
  socket.receive({ type: 'call.snapshot', data: { speech_status: 'open', call: { status: 'active' } } })
  assert.equal(tracks.length, 1)
  assert.equal(worklets.length, 1)
  worklets[0].emit({ pcm: new ArrayBuffer(8000) })
  assert.equal(socket.sent.at(-1).data.speaker, 'caller')
  capture.stop(); worklets[0].emit({ stopped: true })
  socket.receive({ type: 'audio.ack', speaker: 'caller', seq: 0, next_seq: 1 })
  assert.equal(socket.sent.at(-1).type, 'audio.end')
  capture.dispose()
})
