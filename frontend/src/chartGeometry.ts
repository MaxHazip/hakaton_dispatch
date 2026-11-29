export interface ChartPoint { measuredAt: string; score: number | null }

export function chartGeometry(input: ChartPoint[], maxMarkers = 24) {
  const points = [...input].filter(p => Number.isFinite(Date.parse(p.measuredAt)))
    .sort((a, b) => Date.parse(a.measuredAt) - Date.parse(b.measuredAt))
  const start = Date.parse(points[0]?.measuredAt ?? '')
  const end = Date.parse(points.at(-1)?.measuredAt ?? '')
  const x = (index: number) => start === end ? 316 : 36 + (Date.parse(points[index].measuredAt) - start) * 560 / (end - start)
  const y = (score: number) => 164 - score * 1.48
  const path = points.map((point, index) => point.score === null ? '' : `${index > 0 && points[index - 1].score !== null ? 'L' : 'M'}${x(index)} ${y(point.score)}`).join(' ')
  const stride = Math.max(1, Math.ceil(points.length / Math.max(1, maxMarkers - 1)))
  const markers = points.flatMap((point, index) => point.score !== null && (index % stride === 0 || index === points.length - 1 || points[index - 1]?.score === null || points[index + 1]?.score === null) ? [index] : [])
  const ticks = points.length ? Array.from({ length: start === end ? 1 : 5 }, (_, index) => ({ x: start === end ? 316 : 36 + index * 140, at: start === end ? start : start + (end - start) * index / 4 })) : []
  return { points, x, y, path, markers, ticks }
}
