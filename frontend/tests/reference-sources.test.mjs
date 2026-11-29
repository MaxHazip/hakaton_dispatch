import assert from 'node:assert/strict'
import test from 'node:test'
import { referenceSources, searchReferenceSources, callReferenceReading, referenceSections } from '../src/referenceSources.ts'

test('registry lists four distinct originals and searches bibliography only', () => {
  assert.equal(searchReferenceSources('').length, 4)
  assert.equal(new Set(referenceSources.map(item => item.sha256)).size, 4)
  assert(referenceSources.every(item => /^[a-f0-9]{64}$/.test(item.sha256) && item.pages >= item.titlePage))
  assert.deepEqual(searchReferenceSources('инсульт').map(item => item.id), ['kr814_1', 'kr523_3'])
  assert.deepEqual(searchReferenceSources('инфаркт 2024').map(item => item.id), ['kr157_5'])
  assert.deepEqual(searchReferenceSources('КР1095_1').map(item => item.id), ['kr1095_1'])
  assert.deepEqual(searchReferenceSources('несуществующий источник'), [])
})

test('call reading displays archive titles, questions and only explicitly mentioned document topics', () => {
  const caller = text => ({ speaker: 'caller', text })
  const chest = callReferenceReading('chest_pain', [caller('Боль в груди')])
  assert.equal(chest.materials[0].title, 'Боль в груди')
  assert(chest.materials[0].questions.includes('Боль сохраняется сейчас?'))
  assert.equal(chest.documents.length, 0)
  const infarction = callReferenceReading('chest_pain', [caller('Подозрение на инфаркт')])
  assert.deepEqual(infarction.documents.map(item => item.id), ['kr157_5'])
  const stroke = callReferenceReading(null, [caller('Подозрение на инсульт')])
  assert.equal(stroke.materials[0].title, 'Внезапное нарушение речи или движений')
  assert.deepEqual(stroke.documents.map(item => item.id), ['kr814_1', 'kr523_3'])
  assert.equal(referenceSections.kr814_1[1].page, 29)
  assert.equal(referenceSections.kr523_3[1].page, 17)
  assert.deepEqual(callReferenceReading('unknown', [{speaker: 'dispatcher', text: 'Инсульт?'}]), {materials: [], documents: []})
})
