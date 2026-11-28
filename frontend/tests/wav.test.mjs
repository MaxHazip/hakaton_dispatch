import assert from 'node:assert/strict'
import test from 'node:test'
import { readPcmWav } from '../src/audio/wav.ts'
import { readFileSync } from 'node:fs'

function wav() {
  const bytes = new ArrayBuffer(44 + 640)
  const view = new DataView(bytes)
  const tag = (at, text) => [...text].forEach((letter, i) => view.setUint8(at+i, letter.charCodeAt(0)))
  tag(0, 'RIFF'); view.setUint32(4, bytes.byteLength-8, true); tag(8, 'WAVE'); tag(12, 'fmt ')
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true)
  view.setUint32(24, 16000, true); view.setUint32(28, 32000, true)
  view.setUint16(32, 2, true); view.setUint16(34, 16, true); tag(36, 'data'); view.setUint32(40, 640, true)
  return bytes
}

test('reads only PCM payload', () => {
  assert.equal(readPcmWav(wav()).byteLength, 640)
})

test('rejects incompatible or damaged WAV', () => {
  const wrong = wav()
  new DataView(wrong).setUint16(22, 2, true)
  assert.throws(() => readPcmWav(wrong), /PCM16/)
  assert.throws(() => readPcmWav(wav().slice(0, 48)), /WAV/)
})

test('bundled Ilya sample has two synchronized valid tracks', () => {
  const read = role => {
    const bytes = readFileSync(new URL(`../../demo/audio/first-call-${role}.wav`, import.meta.url))
    return readPcmWav(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength))
  }
  assert.equal(read('caller').byteLength, read('dispatcher').byteLength)
})
