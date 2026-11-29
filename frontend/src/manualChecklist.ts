import type { Fact, Question, TranscriptSegment } from './types/contracts'

// Fixed data-entry catalogue. Order carries no clinical meaning.
export const factNames: Record<string, string> = {
  age: 'Возраст',
  blood_pressure: 'Давление',
  chest_pain: 'Боль в груди',
  shortness_of_breath: 'Одышка',
  dizziness: 'Головокружение',
  onset_minutes: 'Время начала (минут назад)',
  loss_of_consciousness: 'Потеря сознания',
  can_speak_full_sentences: 'Может говорить целыми фразами',
  regained_consciousness: 'Сознание восстановилось',
  head_impact: 'Удар головой',
}

export const optionalFields = new Set(['can_speak_full_sentences', 'regained_consciousness', 'head_impact'])
export const booleanFactCodes = new Set(Object.keys(factNames).filter(code => !['age', 'blood_pressure', 'onset_minutes'].includes(code)))

export function manualChecklist(facts: Fact[], transcript: TranscriptSegment[] = [], questionCodes: string[] = [], includeOptional = false) {
  const byCode = new Map(facts.map(fact => [fact.code, fact]))
  const visible = new Set([...questionCodes, ...facts.map(fact => fact.code)])
  return Object.entries(factNames).filter(([code]) => includeOptional || !optionalFields.has(code) || visible.has(code)).map(([code, label]) => {
    const fact = byCode.get(code)
    // Preserve ambiguous ASR punctuation verbatim; never turn it into a numeric fact.
    const ambiguous = (code === 'blood_pressure' || code === 'age') && (!fact || (fact.status === 'unknown' && fact.source !== 'dispatcher'))
      ? transcript.flatMap(segment => {
        if (segment.speaker !== 'caller') return []
        const pattern = code === 'age'
          ? /(?:^|[^\p{L}\p{N}])(?<quote>(?:возраст\s*:?\s*\d{1,3}(?:\s*[-–]?е\s+годы|\s*[-–—]\s*\d{1,3}\s*(?:года?|лет))|с\s+\d{1,3}\s+(?:лет|года?)))(?![\p{L}\p{N}])/giu
          : /(?:^|[^\p{L}\p{N}])(?<quote>(?:давление\s*:?\s*\d{1,3}(?:[.,]\s*\d{1,3}(?!\d|[.,]\d)|(?!\d)(?=\s*(?:$|[,;.!?](?!\d))))|доверение\s*:?\s*\d{1,3}\s+на\s+\d{1,3}(?!\d)))/giu
        return Array.from(segment.text.matchAll(pattern), match => ({ id: segment.id, text: match.groups!.quote }))
      }) : []
    const status = fact?.status === 'conflict' ? 'Противоречие' : fact?.status === 'known'
      ? fact.source === 'dispatcher' ? 'Введено вручную' : 'Извлечено, проверьте' : ambiguous.length ? 'Уточните запись' : 'Не заполнено'
    return { code, label, status, fact, ambiguous }
  })
}

export function reportedSuspicionQuotes(transcript: TranscriptSegment[]) {
  return transcript.filter(segment => segment.speaker === 'caller' &&
    /(?<!\p{L})подозрен[\p{L}]*(?!\p{L})/iu.test(segment.text))
}

/** Training-only assessment of card data completeness. */
export function cardReview(facts: Fact[], questionCodes: string[] = []) {
  const fields = manualChecklist(facts, [], questionCodes)
  const conflicts = fields.filter(field => field.fact?.status === 'conflict')
  const missing = fields.filter(field => !field.fact || field.fact.status === 'unknown')
  const unverified = fields.filter(field => field.fact?.status === 'known' && field.fact.source === 'ai')
  const checked = fields.filter(field => field.fact?.status === 'known' && field.fact.source === 'dispatcher')
  const zone = conflicts.length ? 'red' : missing.length || unverified.length ? 'yellow' : 'green'
  return {
    zone: zone as 'red' | 'yellow' | 'green',
    total: fields.length,
    checked: checked.length,
    conflicts: conflicts.map(field => field.label),
    missing: missing.map(field => field.label),
    unverified: unverified.map(field => field.label),
  }
}

export function unresolvedQuestions(questions: Question[], facts: Fact[]) {
  const byCode = new Map(facts.map(fact => [fact.code, fact]))
  return questions.filter(question => {
    const fact = byCode.get(question.fact_code)
    // A known value is already present in the current snapshot; never repeat its question.
    return question.status !== 'answered' && fact?.status !== 'known'
  })
}

export function canEditCallFacts(status: 'active' | 'completed' | 'cancelled', archived: boolean, hasSave: boolean) {
  return status === 'active' && !archived && hasSave
}

export function factEditorValue(fact: Fact | undefined): string {
  if (!fact || fact.status !== 'known' || fact.value == null) return ''
  if (typeof fact.value === 'object') return `${fact.value.systolic}/${fact.value.diastolic}`
  return String(fact.value)
}
