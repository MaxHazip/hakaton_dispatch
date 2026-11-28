import type { Fact, TranscriptSegment } from './types/contracts'

// Fixed data-entry catalogue. Order carries no clinical meaning.
export const factNames: Record<string, string> = {
  age: 'Возраст',
  blood_pressure: 'Давление',
  chest_pain: 'Боль в груди',
  shortness_of_breath: 'Одышка',
  dizziness: 'Головокружение',
  onset_minutes: 'Время начала (минут назад)',
  loss_of_consciousness: 'Потеря сознания',
}

export function manualChecklist(facts: Fact[], transcript: TranscriptSegment[] = []) {
  const byCode = new Map(facts.map(fact => [fact.code, fact]))
  return Object.entries(factNames).map(([code, label]) => {
    const fact = byCode.get(code)
    // Preserve ambiguous ASR punctuation verbatim; never turn it into a numeric fact.
    const ambiguous = code === 'blood_pressure' && (!fact || (fact.status === 'unknown' && fact.source !== 'dispatcher'))
      ? transcript.flatMap(segment => {
        if (segment.speaker !== 'caller') return []
        return Array.from(segment.text.matchAll(/(?:^|[^\p{L}\p{N}])(?<quote>давление\s*:?\s*\d{1,3}[.,]\d{1,3})(?!\d|[.,]\d)/giu), match => ({ id: segment.id, text: match.groups!.quote }))
      }) : []
    const status = fact?.status === 'conflict' ? 'Противоречие' : fact?.status === 'known'
      ? fact.source === 'dispatcher' ? 'Введено вручную' : 'Извлечено, проверьте' : ambiguous.length ? 'Уточните запись' : 'Не заполнено'
    return { code, label, status, fact, ambiguous }
  })
}

export function factEditorValue(fact: Fact | undefined): string {
  if (!fact || fact.status !== 'known' || fact.value == null) return ''
  if (typeof fact.value === 'object') return `${fact.value.systolic}/${fact.value.diastolic}`
  return String(fact.value)
}
