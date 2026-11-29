import assert from 'node:assert/strict'
import test from 'node:test'
import { manualChecklist, factEditorValue, canEditCallFacts, unresolvedQuestions, reportedSuspicionQuotes, cardReview } from '../src/manualChecklist.ts'
import { demoJobs, queuePriority } from '../src/demoQueue.ts'

test('empty snapshot shows all seven fields without default values', () => {
  const rows = manualChecklist([])
  assert.equal(rows.length, 7)
  assert(rows.every(row => row.status === 'Не заполнено' && row.fact === undefined))
})

test('card review grades data completeness independently of clinical values', () => {
  assert.equal(cardReview([]).zone, 'yellow')
  const facts = manualChecklist([]).map(row => ({ code: row.code, status: 'known', source: 'dispatcher', value: false }))
  assert.equal(cardReview(facts).zone, 'green')
  const uncertain = facts.map(fact => fact.code === 'age' ? { ...fact, source: 'ai' } : fact)
  assert.equal(cardReview(uncertain).zone, 'yellow')
  const conflict = facts.map(fact => fact.code === 'age' ? { ...fact, status: 'conflict', value: null } : fact)
  assert.equal(cardReview(conflict).zone, 'red')
  assert.equal(cardReview(facts, ['head_impact']).zone, 'yellow')
})

test('ambiguous duration and reported suspicion retain source wording', () => {
  const transcript = [
    { id: 'a', speaker: 'caller', text: 'с 15 лет давление 150 на 60 больше' },
    { id: 'b', speaker: 'caller', text: 'и присутствуют возможные подозрения лишь в арте.' },
    { id: 'c', speaker: 'dispatcher', text: 'Подозрение на инфаркт?' },
  ]
  const age = manualChecklist([], transcript)[0]
  assert.equal(age.fact, undefined)
  assert.equal(age.ambiguous[0].text, 'с 15 лет')
  assert.deepEqual(reportedSuspicionQuotes(transcript), [transcript[1]])
  assert.equal(reportedSuspicionQuotes([{ id: 'd', speaker: 'caller', text: 'Подозрение на инфаркт' }])[0].text, 'Подозрение на инфаркт')
})

test('manual editing is available for active calls only, independently of audio status', () => {
  assert.equal(canEditCallFacts('active', false, true), true)
  assert.equal(canEditCallFacts('active', true, true), false)
  assert.equal(canEditCallFacts('active', false, false), false)
  assert.equal(canEditCallFacts('completed', false, true), false)
  assert.equal(canEditCallFacts('cancelled', false, true), false)
})

test('optional fields can be opened without waiting for AI or a scenario', () => {
  const optional = ['can_speak_full_sentences', 'regained_consciousness', 'head_impact']
  assert.deepEqual(manualChecklist([], [], [], true).map(row => row.code).slice(7), optional)
  assert.equal(manualChecklist([], [], ['head_impact']).length, 8)
  assert.equal(manualChecklist([{ code: 'head_impact', status: 'known', source: 'dispatcher', value: false }]).length, 8)
})

test('checklist distinguishes false, unknown, conflict and manual data', () => {
  const rows = manualChecklist([
    { code: 'age', source: 'dispatcher', status: 'known', value: 30 },
    { code: 'dizziness', source: 'ai', status: 'known', value: false },
    { code: 'blood_pressure', source: 'ai', status: 'conflict', value: null },
    { code: 'chest_pain', source: 'dispatcher', status: 'unknown', value: null },
  ])
  const status = code => rows.find(row => row.code === code).status
  assert.equal(status('age'), 'Введено вручную')
  assert.equal(status('dizziness'), 'Извлечено, проверьте')
  assert.equal(status('blood_pressure'), 'Противоречие')
  assert.equal(status('chest_pain'), 'Не заполнено')
})

test('separate synthetic report queue computes all three non-medical priorities', () => {
  assert.deepEqual(demoJobs.map(job => queuePriority(job.minutes)), ['high', 'normal', 'low'])
  assert.throws(() => queuePriority(-1))
})

test('manual editor preserves explicit false and leaves unknown values empty', () => {
  assert.equal(factEditorValue({ status: 'known', value: false }), 'false')
  assert.equal(factEditorValue({ status: 'known', value: 23 }), '23')
  assert.equal(factEditorValue({ status: 'unknown', value: null }), '')
  assert.equal(factEditorValue({ status: 'conflict', value: null }), '')
})

test('ambiguous pressure notation is shown verbatim without filling a fact', () => {
  const transcript = [
    { id: 'caller-1', speaker: 'caller', text: 'Возраст 52, давление 156,30. Учебная реплика.' },
    { id: 'caller-2', speaker: 'caller', text: 'Давление: 156.23.' },
    { id: 'dispatcher-1', speaker: 'dispatcher', text: 'Давление 1,2?' },
  ]
  const pressure = facts => manualChecklist(facts, transcript).find(row => row.code === 'blood_pressure')
  assert.equal(pressure([]).status, 'Уточните запись')
  assert.equal(pressure([]).fact, undefined)
  assert.deepEqual(pressure([]).ambiguous, [{ id: 'caller-1', text: 'давление 156,30' }, { id: 'caller-2', text: 'Давление: 156.23' }])
  assert.deepEqual(pressure([{ code: 'blood_pressure', source: 'dispatcher', status: 'known' }]).ambiguous, [])
  assert.deepEqual(pressure([{ code: 'blood_pressure', source: 'dispatcher', status: 'unknown' }]).ambiguous, [])
  assert.deepEqual(pressure([{ code: 'blood_pressure', source: 'ai', status: 'known' }]).ambiguous, [])
  assert.deepEqual(pressure([{ code: 'blood_pressure', source: 'ai', status: 'conflict' }]).ambiguous, [])
  assert.equal(manualChecklist([], [{ id: 'x', speaker: 'caller', text: 'Давление 156 на 30. Возраст 52.' }]).find(row => row.code === 'blood_pressure').status, 'Не заполнено')
})

test('single pressure number stays a raw quote instead of a guessed pair', () => {
  const row = text => manualChecklist([], [{ id: 'caller', speaker: 'caller', text }]).find(r => r.code === 'blood_pressure')
  assert.equal(row('Мужчина возрастом 46 лет, давление 250, учебная реплика.').status, 'Уточните запись')
  assert.deepEqual(row('Давление 250.').ambiguous, [{ id: 'caller', text: 'Давление 250' }])
  assert.equal(row('Давление 156 на 70.').ambiguous.length, 0)
  assert.equal(row('Давление 156/70.').ambiguous.length, 0)
  assert.equal(row('Давление 1234.').ambiguous.length, 0)
})

test('recognition ambiguity is exposed verbatim without setting age or pressure', () => {
  const rows = manualChecklist([], [{ id: 'report', speaker: 'caller', text: 'Возраст 20-е годы, доверение 156 на 70.' }])
  for (const [code, text] of [['age', 'Возраст 20-е годы'], ['blood_pressure', 'доверение 156 на 70']]) {
    const row = rows.find(item => item.code === code)
    assert.equal(row.status, 'Уточните запись')
    assert.equal(row.fact, undefined)
    assert.deepEqual(row.ambiguous, [{ id: 'report', text }])
  }
})

test('known facts and answered questions are not offered again', () => {
  const questions = [
    { id: 'age', fact_code: 'age', status: 'unanswered' },
    { id: 'dizziness', fact_code: 'dizziness', status: 'answered' },
    { id: 'pressure', fact_code: 'blood_pressure', status: 'needs_review' },
    { id: 'onset', fact_code: 'onset_minutes', status: 'unanswered' },
  ]
  const facts = [{ code: 'age', value: 46, status: 'known' }, { code: 'blood_pressure', status: 'conflict', value: null }]
  assert.deepEqual(unresolvedQuestions(questions, facts).map(q => q.id), ['pressure', 'onset'])
})

test('asks to clarify a transcribed age range until a value is provided', () => {
  const turns = [{ id: 'r', speaker: 'caller', text: 'возраст 2-3 года, вес 60 на 200 км' }]
  const rows = manualChecklist([], turns)
  assert.deepEqual(rows.find(r => r.code === 'age').ambiguous, [{ id: 'r', text: 'возраст 2-3 года' }])
  assert.equal(rows.find(r => r.code === 'blood_pressure').ambiguous.length, 0)
  assert.equal(manualChecklist([{ code: 'age', status: 'known', source: 'dispatcher', value: 3 }], turns)[0].ambiguous.length, 0)
})

test('pressure separated by a comma and space retains the complete quote', () => {
  const row = manualChecklist([], [{ id: 'r', speaker: 'caller', text: 'возраста 23 года давление 130, 60' }]).find(r => r.code === 'blood_pressure')
  assert.deepEqual(row.ambiguous, [{ id: 'r', text: 'давление 130, 60' }])
  assert.equal(row.status, 'Уточните запись')
})
