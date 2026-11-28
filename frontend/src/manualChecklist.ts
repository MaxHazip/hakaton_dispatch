import type { Fact } from './types/contracts'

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

export function manualChecklist(facts: Fact[]) {
  const byCode = new Map(facts.map(fact => [fact.code, fact]))
  return Object.entries(factNames).map(([code, label]) => {
    const fact = byCode.get(code)
    const status = fact?.status === 'conflict' ? 'Противоречие' : fact?.status === 'known'
      ? fact.source === 'dispatcher' ? 'Введено вручную' : 'Извлечено, проверьте' : 'Не заполнено'
    return { code, label, status, fact }
  })
}
