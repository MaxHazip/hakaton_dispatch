import assert from 'node:assert/strict'
import test from 'node:test'
import { discoverAudioInputs, microphoneError } from '../src/audio/devices.ts'

test('aliases do not count as separate microphones; probe stops', async () => {
  let stopped = false
  const media = {
    getUserMedia: async () => ({ getTracks: () => [{ stop: () => { stopped = true } }] }),
    enumerateDevices: async () => ['default', 'communications', 'real'].map(deviceId => ({kind: 'audioinput', deviceId})),
  }
  assert.deepEqual((await discoverAudioInputs(media, true)).map(d => d.deviceId), ['real'])
  assert(stopped)
  media.enumerateDevices = async () => [{kind: 'audioinput', deviceId: 'default'}]
  assert.equal((await discoverAudioInputs(media, true))[0].deviceId, 'default')
})

test('insecure origins and permission errors explain resolution', async () => {
  await assert.rejects(discoverAudioInputs(undefined, false), /localhost/)
  assert.match(microphoneError(new DOMException('denied', 'NotAllowedError')), /разрешения/)
})
