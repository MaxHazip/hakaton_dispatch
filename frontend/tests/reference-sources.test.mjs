import assert from 'node:assert/strict'
import test from 'node:test'
import { referenceSources, searchReferenceSources } from '../src/referenceSources.ts'

test('registry lists four distinct originals and searches bibliography only', () => {
  assert.equal(searchReferenceSources('').length, 4)
  assert.equal(new Set(referenceSources.map(item => item.sha256)).size, 4)
  assert(referenceSources.every(item => /^[a-f0-9]{64}$/.test(item.sha256) && item.pages >= item.titlePage))
  assert.deepEqual(searchReferenceSources('инсульт').map(item => item.id), ['kr814_1', 'kr523_3'])
  assert.deepEqual(searchReferenceSources('инфаркт 2024').map(item => item.id), ['kr157_5'])
  assert.deepEqual(searchReferenceSources('КР1095_1').map(item => item.id), ['kr1095_1'])
  assert.deepEqual(searchReferenceSources('несуществующий источник'), [])
})
