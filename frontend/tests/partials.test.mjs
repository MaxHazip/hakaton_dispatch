import assert from 'node:assert/strict'
import test from 'node:test'
import { clearPartialsForCall, updatePartial, visiblePartials } from '../src/audio/partials.ts'

const frame = (speaker, start_ms, text, call_id = 'call') => ({
  type: 'transcript.partial', speaker, start_ms, text, call_id,
})
const snapshot = { call: { id: 'call', status: 'active' }, speech_status: 'open', transcript: [] }

test('updates in place and preserves the other speaker', () => {
  const caller = frame('caller', 0, 'first')
  const dispatcher = frame('dispatcher', 100, 'reply')
  let state = updatePartial(updatePartial({}, caller), dispatcher)
  const updated = { ...caller, text: 'first sentence' }
  state = updatePartial(state, updated)
  assert.deepEqual(visiblePartials(state, snapshot), { caller: updated, dispatcher })
  assert.strictEqual(updatePartial(state, frame('dispatcher', 0, 'older')), state)
})

test('finalized windows never reappear, including when there was no final text', () => {
  const caller = frame('caller', 0, 'draft')
  const dispatcher = frame('dispatcher', 250, 'reply')
  const state = updatePartial(updatePartial({}, caller), dispatcher)
  const final = { ...snapshot, transcript: [{ speaker: 'caller', end_ms: 900 }] }
  assert.deepEqual(visiblePartials(state, final), { dispatcher })

  const cleared = updatePartial(state, { ...caller, text: '' })
  assert.deepEqual(visiblePartials(updatePartial(cleared, caller), snapshot), { dispatcher })
  const next = frame('caller', 1000, 'next')
  assert.deepEqual(visiblePartials(updatePartial(cleared, next), final), { caller: next, dispatcher })
})

test('hides drafts for archived calls, terminal audio and different calls', () => {
  const caller = frame('caller', 0, 'draft')
  const state = updatePartial({}, caller)
  assert.deepEqual(visiblePartials(state, { ...snapshot, call: { id: 'call', status: 'completed' } }), {})
  assert.deepEqual(visiblePartials(state, { ...snapshot, speech_status: 'draining' }), {})
  assert.deepEqual(visiblePartials(state, { ...snapshot, call: { id: 'another', status: 'active' } }), {})
  assert.strictEqual(clearPartialsForCall(state, 'another'), state)
  assert.deepEqual(clearPartialsForCall(state, 'call'), {})
})
