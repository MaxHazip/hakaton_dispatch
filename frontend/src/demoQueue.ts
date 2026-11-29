/** Standalone, non-medical simulation of a report export queue. */
export const demoJobs = [
  { id: 'export-1', label: 'Экспорт учебного отчёта A', minutes: 5 },
  { id: 'export-2', label: 'Экспорт учебного отчёта B', minutes: 40 },
  { id: 'export-3', label: 'Экспорт учебного отчёта C', minutes: 120 },
] as const

export function queuePriority(minutes: number): 'high' | 'normal' | 'low' {
  if (!Number.isFinite(minutes) || minutes < 0) throw Error('Invalid demo deadline')
  return minutes <= 10 ? 'high' : minutes <= 60 ? 'normal' : 'low'
}
