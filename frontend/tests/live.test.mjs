import assert from 'node:assert/strict'
import test from 'node:test'
import { startLiveCapture } from '../src/audio/live.ts'

function fixture(t, failSecond = false) {
  const tracks = [], worklets = [], sockets = [], errors = []
  const timers = new Map()
  let nextTimer = 0
  t.mock.method(globalThis, 'setTimeout', (callback, delay) => {
    const id = ++nextTimer
    timers.set(id, { callback, delay })
    return id
  })
  t.mock.method(globalThis, 'clearTimeout', id => timers.delete(id))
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
    createMediaStreamSource() { return { connect() {}, disconnect() {} } }
  })
  mock('AudioWorkletNode', class {
    constructor(_context, _name, options) { this.options = options; worklets.push(this) }
    port = { postMessage: () => {} }
    connect() {}
    disconnect() {}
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
  return { tracks, worklets, sockets, errors, options, timers }
}

test('two independent channels and end only after both are stopped and acknowledged', async t => {
  const { tracks, worklets, sockets, options, errors } = fixture(t)
  const metrics = []
  options.onMetrics = sample => metrics.push(sample)
  const capture = await startLiveCapture(options)
  assert.equal(worklets[0].options.channelCount, 1)
  assert.equal(worklets[1].options.channelCountMode, 'explicit')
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
  assert.equal(metrics.at(-1).chunks, 3)
  assert.equal(metrics.at(-1).pending, 0)
  assert.equal(metrics.at(-1).queuePeak, 3)
  assert.equal(metrics.at(-1).levels.caller.zeroPct, 100)
  assert.equal(metrics.at(-1).levels.dispatcher.rmsDbfs, -120)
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


test('WebSocket forwards only current-channel previews and clears them on stop', async t => {
  const { sockets, options } = fixture(t)
  const previews = []
  const clears = []
  delete options.devices
  options.callerOnly = 'c'
  options.onPartial = frame => previews.push(frame.text)
  options.onClearPartials = id => clears.push(id)
  const capture = await startLiveCapture(options)
  const socket = sockets[0]
  const frame = { type: 'transcript.partial', call_id: 'test', speaker: 'caller', start_ms: 0, text: 'first' }
  socket.receive(frame)
  socket.receive({ type: 'call.ready', next_seq: { caller: 0, dispatcher: 0 } })
  socket.receive({ type: 'call.snapshot', data: { revision: 1, speech_status: 'open', call: { status: 'active' } } })
  socket.receive(frame)
  socket.receive({ ...frame, speaker: 'dispatcher', text: 'ignored' })
  socket.receive({ ...frame, call_id: 'previous', text: 'ignored' })
  socket.receive({ ...frame, text: 'updated' })
  capture.stop()
  socket.receive({ ...frame, text: 'late' })
  assert.deepEqual(previews, ['first', 'updated'])
  assert.deepEqual(clears, ['test'])
  socket.receive({ type: 'call.snapshot', data: { revision: 2, speech_status: 'complete', call: { status: 'active' } } })
  assert.equal(socket.readyState, 3)
})

test('an explicitly cancelled call closes the socket and drops late drafts without an ASR error', async t => {
  const { sockets, options, errors } = fixture(t)
  const previews = []
  const clears = []
  options.onPartial = frame => previews.push(frame.text)
  options.onClearPartials = id => clears.push(id)
  await startLiveCapture(options)
  const socket = sockets[0]
  socket.receive({ type: 'call.ready', next_seq: { caller: 0, dispatcher: 0 } })
  socket.receive({ type: 'call.snapshot', data: { revision: 0, speech_status: 'open', call: { status: 'active' } } })
  socket.receive({ type: 'transcript.partial', call_id: 'test', speaker: 'caller', start_ms: 0, text: 'first' })
  socket.receive({ type: 'call.snapshot', data: { revision: 1, speech_status: 'failed', call: { status: 'cancelled' } } })
  socket.receive({ type: 'transcript.partial', call_id: 'test', speaker: 'caller', start_ms: 0, text: 'late' })
  assert.deepEqual(previews, ['first'])
  assert.ok(clears.includes('test'))
  assert.deepEqual(errors, [])
  assert.equal(socket.readyState, 3)
})

test('server backpressure retries the same PCM and prevents a premature audio.end', async t => {
  const { worklets, sockets, options, errors, timers } = fixture(t)
  delete options.devices
  options.callerOnly = 'c'
  const capture = await startLiveCapture(options)
  const socket = sockets[0]
  socket.receive({ type: 'call.ready', next_seq: { caller: 0, dispatcher: 0 } })
  socket.receive({ type: 'call.snapshot', data: { speech_status: 'open', call: { status: 'active' } } })
  worklets[0].emit({ pcm: new Uint8Array(8000).fill(1).buffer })
  const original = socket.sent.at(-1)
  socket.receive({ type: 'error', error: { code: 'AUDIO_BACKPRESSURE', retryable: true } })
  capture.stop()
  worklets[0].emit({ stopped: true })
  assert.equal(socket.sent.length, 1)
  const retry = [...timers.values()].find(timer => timer.delay === 250)
  assert.ok(retry)
  retry.callback()
  assert.deepEqual(socket.sent, [original, original])
  socket.receive({ type: 'audio.ack', speaker: 'caller', seq: 0, next_seq: 1 })
  assert.equal(socket.sent.at(-1).type, 'audio.end')
  assert.deepEqual(errors, [])
  capture.dispose()
})

test('temporary server backpressure retains more than twenty audio chunks', async t => {
  const { worklets, sockets, options, errors, timers } = fixture(t)
  const backlog = []
  options.onBacklog = delayed => backlog.push(delayed)
  const capture = await startLiveCapture(options)
  const socket = sockets[0]
  socket.receive({ type: 'call.ready', next_seq: { caller: 0, dispatcher: 0 } })
  socket.receive({ type: 'call.snapshot', data: { speech_status: 'open', call: { status: 'active' } } })
  worklets[0].emit({ pcm: new ArrayBuffer(8000) })
  socket.receive({ type: 'error', error: { code: 'AUDIO_BACKPRESSURE', retryable: true } })
  for (let i = 0; i < 79; i++) worklets[i % 2].emit({ pcm: new ArrayBuffer(8000) })
  assert.deepEqual(errors, [])
  capture.stop()
  worklets.forEach(worklet => worklet.emit({ stopped: true }))
  const retry = [...timers.values()].find(timer => timer.delay === 250)
  retry.callback()
  for (let i = 0; i < 80; i++) {
    const frame = socket.sent.at(-1)
    assert.equal(frame.type, 'audio.chunk')
    socket.receive({ type: 'audio.ack', speaker: frame.data.speaker, seq: frame.data.seq, next_seq: frame.data.seq + 1 })
  }
  assert.equal(socket.sent.at(-1).type, 'audio.end')
  assert.deepEqual(errors, [])
  assert.deepEqual(backlog, [true, false])
  capture.dispose()
})
