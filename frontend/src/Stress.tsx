import {
  Activity,
  AudioLines,
  Clock3,
  Gauge,
  HeartPulse,
  Hourglass,
  PhoneCall,
  Play,
} from 'lucide-react'
import { PageHeader, PanelHeading, ZoneBadge, zoneNames } from './Shell'
import { ShiftChart } from './ShiftChart'
import { demoSpeechSignals, demoWorkload, stressTimeline } from './stressDemo'

const formatTime = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit' })

export function StressPage({ index, onNext }: { index: number; onNext: () => void }) {
  const point = stressTimeline[index]
  const { result } = point
  const workload = demoWorkload(point, index)
  const speech = demoSpeechSignals(index)
  const hours = Math.floor(workload.shift_elapsed_seconds / 3600)
  const minutes = Math.floor((workload.shift_elapsed_seconds % 3600) / 60)
  const score = result.score

  return (
    <>
      <PageHeader
        title="Эмоциональный щит"
        description="Личный индикатор рабочей нагрузки за текущую смену."
      >
        <button
          className="button button-secondary"
          type="button"
          disabled={index >= stressTimeline.length - 1}
          onClick={onNext}
        >
          <Play size={16} /> Следующее измерение
        </button>
      </PageHeader>
      <div className="shield-grid">
        <section className="panel gauge-panel">
          <PanelHeading
            icon={<HeartPulse size={21} />}
            title="Текущая нагрузка"
            caption="Экспериментальная оценка"
          />
          <div
            className={`gauge zone-${result.zone}`}
            aria-label={
              score === null
                ? zoneNames.unknown
                : `Индекс ${score} из 100, ${zoneNames[result.zone]}`
            }
          >
            <svg viewBox="0 0 208 128" aria-hidden="true">
              <path d="M18 108a86 86 0 0 1 172 0" pathLength="100" className="gauge-track" />
              {score !== null && (
                <path
                  d="M18 108a86 86 0 0 1 172 0"
                  pathLength="100"
                  strokeDasharray={`${score} 100`}
                  className="gauge-progress"
                />
              )}
            </svg>
            <div className="gauge-value">
              <strong>{score ?? '—'}</strong>
              <span>{score === null ? 'Нет оценки' : 'из 100'}</span>
            </div>
          </div>
          <div className="gauge-label">
            <ZoneBadge zone={result.zone} />
          </div>
          <p className="gauge-caption">
            <Clock3 size={14} /> Обновлено в {formatTime.format(new Date(point.measured_at))}
          </p>
        </section>
        <ShiftChart
          points={stressTimeline.slice(0, index + 1).map(({ measured_at, result }) => ({
            measuredAt: measured_at,
            score: result.score,
          }))}
        />
        <section className="panel">
          <PanelHeading
            icon={<Activity size={20} />}
            title="Что повлияло"
            caption="Причины изменения показателя"
          />
          <ul className="factor-list">
            {result.factors.map((factor) => (
              <li key={factor.code}>
                <span className="factor-icon">
                  {factor.code === 'workload' ? <PhoneCall size={18} /> : <AudioLines size={18} />}
                </span>
                <div>
                  <strong>
                    {factor.code === 'workload' ? 'Нагрузка смены' : 'Речевые признаки'}
                  </strong>
                  <p>{factor.explanation}</p>
                </div>
                {factor.contribution > 0 && <b>+{factor.contribution}</b>}
              </li>
            ))}
          </ul>
          {speech && (
            <dl className="speech-signals" aria-label="Учебные речевые параметры">
              <div>
                <dt>Темп речи</dt>
                <dd>{speech.pace} сл/мин</dd>
              </div>
              <div>
                <dt>Высота голоса</dt>
                <dd>{speech.tone} Гц</dd>
              </div>
              <div>
                <dt>Разброс интонации</dt>
                <dd>{speech.intonationSpread} Гц</dd>
              </div>
            </dl>
          )}
        </section>
        <section className="panel">
          <PanelHeading
            icon={<Gauge size={20} />}
            title="Текущая смена"
            caption="Учебные данные о вызовах"
          />
          <dl className="shift-stats">
            <div>
              <PhoneCall size={16} />
              <dt>Вызовов за смену</dt>
              <dd>{workload.calls_this_shift}</dd>
            </div>
            <div>
              <Activity size={16} />
              <dt>Высокая срочность за час</dt>
              <dd>{workload.high_priority_calls_last_60m}</dd>
            </div>
            <div>
              <Hourglass size={16} />
              <dt>Длительность смены</dt>
              <dd>
                {hours} ч {minutes} мин
              </dd>
            </div>
          </dl>
        </section>
      </div>
    </>
  )
}
