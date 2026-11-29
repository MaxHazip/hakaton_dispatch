import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import vm from 'node:vm'

test('stopping emits even a short PCM tail once, with only the required zero padding', () => {
  let Worklet
  const messages = []
  const AudioWorkletProcessor = class {
    port = { postMessage: data => messages.push(data) }
  }
  vm.runInNewContext(readFileSync(new URL('../public/live-pcm.js', import.meta.url), 'utf8'), {
    AudioWorkletProcessor,
    registerProcessor: (_name, implementation) => { Worklet = implementation },
  })
  const worklet = new Worklet()
  worklet.process([[new Float32Array(128).fill(0.5)]])
  worklet.port.onmessage({ data: 'stop' })
  worklet.port.onmessage({ data: 'stop' })
  assert.equal(messages.length, 2)
  assert.equal(messages[1].stopped, true)
  const pcm = new DataView(messages[0].pcm)
  assert.equal(pcm.byteLength, 640)
  assert.equal(pcm.getInt16(127 * 2, true), 16383)
  assert.equal(pcm.getInt16(128 * 2, true), 0)
  assert.equal(pcm.getInt16(319 * 2, true), 0)
})
