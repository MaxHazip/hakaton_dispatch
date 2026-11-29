import type { Dashboard } from './types/contracts'

// Do not interpolate missing/suppressed aggregate buckets or combine partial groups.
export function departmentTrend(dashboards: Pick<Dashboard, 'history'>[]) {
  const series = dashboards.map(({ history }) => new Map(history.map(point => [point.measured_at, point])))
  const times = new Set(series.flatMap(items => [...items.keys()]))
  return [...times].sort((a, b) => Date.parse(a) - Date.parse(b)).map(measuredAt => {
    const values = series.map(items => {
      const point = items.get(measuredAt)
      return point && !point.suppressed ? point.mean_score : null
    })
    return {
      measuredAt,
      score: values.every((value): value is number => value !== null)
        ? values.reduce((sum, value) => sum + value, 0) / values.length : null,
    }
  })
}
