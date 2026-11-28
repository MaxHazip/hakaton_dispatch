import { useState } from 'react'
import { Activity, AudioLines, Clock3, Gauge, HeartPulse, Hourglass, PhoneCall, Play, TrendingUp } from 'lucide-react'
import { PageHeader, PanelHeading, ZoneBadge, zoneNames } from './Shell'
import { demoSpeechSignals, demoWorkload, stressTimeline } from './stressDemo'
import type { StressPoint } from './types/contracts'

const formatTime = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit' })

function ShiftChart({ points }: { points: StressPoint[] }) {
  const [selection, setSelection] = useState<number | null>(null)
  const peak = points.reduce((best, point, index) =>
    (point.result.score ?? -1) > (points[best].result.score ?? -1) ? index : best, 0)
  const selected = Math.min(selection ?? points.length - 1, points.length - 1)
  const activePoint = points[selected]
  const x = (index: number) => 36 + index * 560 / Math.max(1, points.length - 1)
  const y = (score: number) => 164 - score * 1.48
  const path = points.map(({ result }, index) => {
    if (result.score === null) return ''
    const command = index > 0 && points[index - 1].result.score !== null ? 'L' : 'M'
    return `${command}${x(index)} ${y(result.score)}`
  }).join(' ')

  return (
    <section className="panel trend-panel">
      <PanelHeading icon={<TrendingUp size={21} />} title="Нагрузка за смену" caption="Показатель от 0 до 100" />
      <div className="trend-summary">
        <span><b>Пик {points[peak].result.score ?? '—'}</b> · {formatTime.format(new Date(points[peak].measured_at))}</span>
        <span aria-live="polite">{formatTime.format(new Date(activePoint.measured_at))} · {activePoint.result.score === null ? 'Нет оценки' : `${activePoint.result.score} / 100`}</span>
      </div>
      <svg className="shift-chart" viewBox="0 0 612 182" role="img" aria-label="График изменения нагрузки. Выберите измерение под графиком.">
        {[100, 75, 50, 25, 0].map((value) => (
          <g key={value}><line x1="36" y1={y(value)} x2="596" y2={y(value)} /><text x="27" y={y(value) + 4} textAnchor="end">{value}</text></g>
        ))}
        <path d={path} className="trend-line" />
        {points.map(({ result, measured_at }, index) => result.score !== null && (
          <circle key={measured_at} cx={x(index)} cy={y(result.score)} r={index === selected ? 6 : 4}
            className={index === peak ? 'peak-dot' : 'trend-dot'} />
        ))}
      </svg>
      <div className="trend-times" aria-label="Измерения по времени">
        {points.map((point, index) => (
          <button key={point.measured_at} type="button" aria-pressed={index === selected} onClick={() => setSelection(index)}
            title={point.result.score === null ? 'Нет оценки' : `${point.result.score} из 100`}>
            {formatTime.format(new Date(point.measured_at))}
          </button>
        ))}
      </div>
    </section>
  )
}

export function StressPage({ index, onNext, livePoints }: { index: number; onNext: () => void; livePoints?: StressPoint[] }) {
  const points = livePoints ?? stressTimeline.slice(0, index + 1)
  const point = points.at(-1)
  if (!point) return <><PageHeader title="Эмоциональный щит" description="Экспериментальный индикатор учебной смены" /><section className="panel"><ZoneBadge zone="unknown" /><p>Пока нет измерений</p></section></>
  const { result } = point
  const workload = livePoints ? null : demoWorkload(point, index)
  const speech = livePoints ? null : demoSpeechSignals(index)
  const hours = Math.floor((workload?.shift_elapsed_seconds ?? 0) / 3600)
  const minutes = Math.floor((workload?.shift_elapsed_seconds ?? 0) % 3600 / 60)
  const score = result.score

  return (
    <>
      <PageHeader title="Эмоциональный щит" description="Личный индикатор рабочей нагрузки за текущую смену.">
        {!livePoints && <button className="button button-secondary" type="button" disabled={index >= stressTimeline.length - 1} onClick={onNext}>
          <Play size={16} /> Следующее измерение
        </button>}
      </PageHeader>
      <div className="shield-grid">
        <section className="panel gauge-panel">
          <PanelHeading icon={<HeartPulse size={21} />} title="Текущая нагрузка" caption="Экспериментальная оценка" />
          <div className={`gauge gauge-${result.zone}`} aria-label={score === null ? zoneNames.unknown : `Индекс ${score} из 100, ${zoneNames[result.zone]}`}>
            <svg viewBox="0 0 208 128" aria-hidden="true">
              <path d="M18 108a86 86 0 0 1 172 0" pathLength="100" className="gauge-track" />
              {score !== null && <path d="M18 108a86 86 0 0 1 172 0" pathLength="100" strokeDasharray={`${score} 100`} className="gauge-progress" />}
            </svg>
            <div className="gauge-value"><strong>{score ?? '—'}</strong><span>{score === null ? 'Нет оценки' : 'из 100'}</span></div>
          </div>
          <div className="gauge-label"><ZoneBadge zone={result.zone} /></div>
          <p className="gauge-caption"><Clock3 size={14} /> Обновлено в {formatTime.format(new Date(point.measured_at))}</p>
        </section>
        <ShiftChart points={points} />
        <section className="panel">
          <PanelHeading icon={<Activity size={20} />} title="Что повлияло" caption="Причины изменения показателя" />
          <ul className="factor-list">
            {result.factors.map((factor) => (
              <li key={factor.code}>
                <span className="factor-icon">{factor.code === 'workload' ? <PhoneCall size={18} /> : <AudioLines size={18} />}</span>
                <div><strong>{factor.code === 'workload' ? 'Нагрузка смены' : 'Речевые признаки'}</strong><p>{factor.explanation}</p></div>
                {factor.contribution > 0 && <b>+{factor.contribution}</b>}
              </li>
            ))}
          </ul>
          {speech && (
            <dl className="speech-signals" aria-label="Учебные речевые параметры">
              <div><dt>Темп речи</dt><dd>{speech.pace} сл/мин</dd></div>
              <div><dt>Высота голоса</dt><dd>{speech.tone} Гц</dd></div>
              <div><dt>Разброс интонации</dt><dd>{speech.intonationSpread} Гц</dd></div>
            </dl>
          )}
        </section>
        {workload && <section className="panel">
          <PanelHeading icon={<Gauge size={20} />} title="Текущая смена" caption="Учебные данные о вызовах" />
          <dl className="shift-stats">
            <div><PhoneCall size={16} /><dt>Вызовов за смену</dt><dd>{workload.calls_this_shift}</dd></div>
            <div><Activity size={16} /><dt>Высокая срочность за час</dt><dd>{workload.high_priority_calls_last_60m}</dd></div>
            <div><Hourglass size={16} /><dt>Длительность смены</dt><dd>{hours} ч {minutes} мин</dd></div>
          </dl>
        </section>}
      </div>
    </>
  )
}
