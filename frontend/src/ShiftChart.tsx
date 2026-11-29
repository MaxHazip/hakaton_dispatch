import { useState } from 'react'
import { TrendingUp } from 'lucide-react'
import { PanelHeading } from './Shell'
import { chartGeometry } from './chartGeometry'

export interface ShiftChartPoint {
  measuredAt: string
  score: number | null
}

const timeFormat = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit' })
const scoreFormat = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 })

export function ShiftChart({
  points: input,
  title = 'Нагрузка за смену',
  caption = 'Показатель от 0 до 100',
  showPeaks = false,
}: {
  points: ShiftChartPoint[]
  title?: string
  caption?: string
  showPeaks?: boolean
}) {
  const { points, x, y, path, markers, ticks } = chartGeometry(input)
  const [selection, setSelection] = useState<number | null>(null)
  const peak = points.reduce<number | null>((best, { score }, index) => {
    if (score === null) return best
    return best === null || score > (points[best].score ?? -1) ? index : best
  }, null)
  const peaks = showPeaks
    ? points.filter(({ score }, index) => {
        if (index === peak) return true
        const before = points[index - 1]?.score
        const after = points[index + 1]?.score
        return score !== null && before != null && after != null && score > before && score > after
      }).sort((a, b) => (b.score ?? -1) - (a.score ?? -1)).slice(0, 5)
    : []
  const selected = Math.min(selection ?? points.length - 1, points.length - 1)
  const active = points[selected]

  function time(point: ShiftChartPoint) {
    return timeFormat.format(new Date(point.measuredAt))
  }

  function scoreLabel(score: number | null) {
    return score === null ? 'Нет оценки' : `${scoreFormat.format(score)} / 100`
  }

  return (
    <section className={`panel trend-panel${showPeaks ? ' supervisor-trend' : ''}`}>
      <PanelHeading icon={<TrendingUp size={21} />} title={title} caption={caption} />
      {peak === null ? (
        <p className="empty-message">Пока нет измерений за смену.</p>
      ) : (
        <div className="trend-content">
          <div className="trend-summary">
            <span>
              <b>Пик {scoreLabel(points[peak].score)}</b> · {time(points[peak])}
            </span>
            <span aria-live="polite">
              {time(active)} · {scoreLabel(active.score)}
            </span>
          </div>
          <svg
            className="shift-chart"
            viewBox="0 0 612 200"
            role="img"
            aria-label="График изменения нагрузки. Выберите измерение под графиком."
          >
            {[100, 75, 50, 25, 0].map((value) => (
              <g key={value}>
                <line x1="36" y1={y(value)} x2="596" y2={y(value)} />
                <text x="27" y={y(value) + 4} textAnchor="end">
                  {value}
                </text>
              </g>
            ))}
            <path d={path} className="trend-line" />
            {ticks.map((tick, index) => <text key={index} x={tick.x} y="190" textAnchor={ticks.length === 1 ? 'middle' : index === 0 ? 'start' : index === ticks.length - 1 ? 'end' : 'middle'}>{timeFormat.format(new Date(tick.at))}</text>)}
            {points.map(
              (point, index) =>
                point.score !== null && (markers.includes(index) || index === selected || index === peak) && (
                  <circle
                    key={`${point.measuredAt}:${index}`}
                    cx={x(index)}
                    cy={y(point.score)}
                    r={index === selected ? 5 : index === peak ? 4 : 1.8}
                    className={index === peak || peaks.includes(point) ? 'peak-dot' : 'trend-dot'}
                  />
                ),
            )}
          </svg>
          <label className="trend-selector">Измерение {selected + 1} из {points.length}<input aria-label="Выбрать измерение" type="range" min={0} max={points.length - 1} value={selected} onChange={event => setSelection(Number(event.target.value))} /></label>
          {showPeaks && (
            <div className="trend-peaks">
              <h3>Пиковые нагрузки</h3>
              <ul>
                {peaks.map((point) => (
                  <li key={point.measuredAt}>
                    <button
                      type="button"
                      onClick={() => setSelection(points.indexOf(point))}
                      aria-pressed={active === point}
                    >
                      <strong>{scoreLabel(point.score)}</strong>
                      <time dateTime={point.measuredAt}>{time(point)}</time>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
