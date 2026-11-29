import assert from 'node:assert/strict'
import test from 'node:test'
import sources from '../src/question-sources.generated.json' with { type: 'json' }
import { questionSource } from '../src/questionSources.ts'

test('source metadata is bound to the exact version, not guessed from a complaint', () => {
  assert(sources.length > 0)
  for (const source of sources) {
    assert.match(source.version, /^[a-f0-9]{64}$/)
    assert.deepEqual(questionSource(source.id, source.version), source)
    assert.equal(questionSource(source.id, 'different-version'), null)
  }
  assert.equal(questionSource(null, null), null)
  assert.equal(questionSource('unknown', sources[0].version), null)
})
