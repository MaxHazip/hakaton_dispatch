import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import {
  ArrowUpRight,
  AudioLines,
  Check,
  ChevronRight,
  ClipboardCheck,
  ClipboardList,
  Headphones,
  History,
  MessageCircleQuestion,
  Pause,
  PhoneCall,
  Play,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  UserRound,
} from 'lucide-react'
import { demoTurns, priorityNames } from './demo'
import type { ArchivedCall } from './demo'
import { PageHeader, PanelHeading, ZoneBadge } from './Shell'
import type { CallDetail, Fact, Priority, TriageEdit } from './types/contracts'

const factNames: Record<string, string> = {
  age: 'Возраст',
  blood_pressure: 'Давление',
  chest_pain: 'Боль в груди',
  shortness_of_breath: 'Одышка',
}
const dateFormat = new Intl.DateTimeFormat('ru-RU', {
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
})
const callLabels = {
  active: 'Активный вызов',
  completed: 'Вызов завершён',
  cancelled: 'Вызов отменён',
}
const analysisLabels = {
  pending: 'Ожидание анализа',
  ready: 'Категория не определена',
  insufficient_data: 'Недостаточно данных',
  unavailable: 'ИИ недоступен',
}

function timestamp(ms: number) {
  const seconds = Math.floor(ms / 1000)
  return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`
}

function formatFact(fact: Fact) {
  if (fact.status === 'conflict') return 'Противоречие'
  if (fact.value === null) return 'Не указано'
  if (typeof fact.value === 'boolean') return fact.value ? 'Да' : 'Нет'
  if (typeof fact.value === 'object')
    return `${fact.value.systolic}/${fact.value.diastolic} мм рт. ст.`
  if (fact.unit === 'years') return `${fact.value} лет`
  return [fact.value, fact.unit].filter((value) => value != null).join(' ')
}

function Transcript({ snapshot, evidence }: { snapshot: CallDetail; evidence: string | null }) {
  const transcriptRef = useRef<HTMLDivElement>(null)
  const segmentCount = snapshot.transcript.length

  useEffect(() => {
    const list = transcriptRef.current
    if (list) list.scrollTop = list.scrollHeight
  }, [segmentCount])

  return (
    <section className="panel transcript-panel">
      <PanelHeading
        icon={<AudioLines size={21} />}
        title="Транскрипция"
        caption="Реплики по ролям и времени"
      />
      <div className="transcript" ref={transcriptRef} aria-label="Реплики звонка">
        {snapshot.transcript.map((segment) => {
          const caller = segment.speaker === 'caller'
          return (
            <article
              className={`segment ${caller ? 'segment-caller' : 'segment-dispatcher'} ${evidence === segment.id ? 'highlighted' : ''}`}
              id={`segment-${segment.id}`}
              key={segment.id}
              tabIndex={-1}
            >
              <span className="segment-icon">
                {caller ? <UserRound size={16} /> : <Headphones size={16} />}
              </span>
              <div>
                <header>
                  <strong>{caller ? 'Заявитель' : 'Диспетчер'}</strong>
                  <time>{timestamp(segment.start_ms)}</time>
                </header>
                <p>{segment.text}</p>
              </div>
            </article>
          )
        })}
      </div>
    </section>
  )
}

function CallScript({ snapshot, archived = false }: { snapshot: CallDetail; archived?: boolean }) {
  const next = snapshot.questions.find((item) => item.status !== 'answered')
  return (
    <section className="panel script-panel">
      <PanelHeading
        icon={<MessageCircleQuestion size={21} />}
        title={archived ? 'Протокол разговора' : 'Скрипт разговора'}
        caption="Учебный порядок уточнений"
      />
      <ol className="script-list">
        {snapshot.questions.map((question, index) => {
          const current = question.id === next?.id && snapshot.call.status === 'active'
          return (
            <li
              className={current ? 'script-current' : undefined}
              key={question.id}
              aria-current={current ? 'step' : undefined}
            >
              <span className="step-number">
                {question.status === 'answered' ? <Check size={15} /> : index + 1}
              </span>
              <div>
                {current && <small>Спросить сейчас</small>}
                <strong>{question.text}</strong>
              </div>
            </li>
          )
        })}
      </ol>
      {!archived && (
        <div className="reply-note">
          <strong>Как ответить</strong>
          <p>
            {next
              ? '«Я вас слышу. Уточню несколько деталей и запишу ваши ответы».'
              : 'Кратко повторите записанные сведения и попросите заявителя подтвердить их.'}
          </p>
        </div>
      )}
    </section>
  )
}

function FactList({
  snapshot,
  onEvidence,
}: {
  snapshot: CallDetail
  onEvidence: (id: string) => void
}) {
  return (
    <section className="panel">
      <PanelHeading
        icon={<ClipboardList size={20} />}
        title="Факты вызова"
        caption="Проверка по репликам"
      />
      <ul className="fact-list">
        {snapshot.facts.map((fact) => (
          <li key={fact.code}>
            <span>{factNames[fact.code] ?? fact.code}</span>
            <strong>{formatFact(fact)}</strong>
            {fact.evidence_segment_ids.map((id) => {
              const segment = snapshot.transcript.find((entry) => entry.id === id)
              return (
                segment && (
                  <button
                    className="evidence-link"
                    type="button"
                    key={id}
                    aria-label={`К реплике: ${factNames[fact.code] ?? fact.code}`}
                    onClick={() => onEvidence(id)}
                  >
                    {timestamp(segment.start_ms)} <ArrowUpRight size={13} />
                  </button>
                )
              )
            })}
          </li>
        ))}
      </ul>
    </section>
  )
}

function DecisionForm({
  snapshot,
  reviewed,
  onConfirm,
  onFinish,
}: {
  snapshot: CallDetail
  reviewed: boolean
  onConfirm: (edit: TriageEdit) => void
  onFinish: () => void
}) {
  const [priority, setPriority] = useState<Priority | ''>('')
  const [reason, setReason] = useState('')
  const decision = snapshot.decision
  const active = snapshot.call.status === 'active'

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!priority || !reason.trim() || !active) return
    onConfirm({
      expected_revision: snapshot.revision,
      reviewed_analysis_revision: snapshot.analysis_revision,
      priority,
      reason: reason.trim(),
    })
  }

  return (
    <section className="panel">
      <PanelHeading icon={<ClipboardCheck size={21} />} title="Решение диспетчера" />
      {decision && (
        <div className={`decision-feedback zone-${reviewed ? 'green' : 'yellow'}`} role="status">
          {reviewed ? <Check size={17} /> : <ShieldAlert size={17} />}
          <div>
            <strong>
              {reviewed ? 'Решение подтверждено' : 'Данные изменились. Перепроверьте решение.'}
            </strong>
            <p>
              {priorityNames[decision.priority]} · {decision.reason}
            </p>
          </div>
        </div>
      )}
      {active && (
        <form className="decision-form" onSubmit={submit}>
          <label>
            Срочность
            <select
              required
              value={priority}
              onChange={(event) => setPriority(event.target.value as Priority | '')}
            >
              <option value="" disabled>
                Выберите срочность
              </option>
              <option value="green">Зелёная</option>
              <option value="yellow">Жёлтая</option>
              <option value="red">Красная</option>
            </select>
          </label>
          <label>
            Причина решения
            <textarea
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              required
              maxLength={500}
              rows={2}
              placeholder="Кратко укажите основание"
            />
          </label>
          <button
            className="button button-secondary"
            disabled={!priority || !reason.trim()}
            type="submit"
          >
            <Check size={17} /> Подтвердить решение
          </button>
          <button
            className="button button-primary"
            disabled={!reviewed}
            type="button"
            onClick={onFinish}
          >
            <ClipboardCheck size={17} /> Сохранить карточку вызова
          </button>
        </form>
      )}
    </section>
  )
}

function HistoryView({ records, activeId }: { records: ArchivedCall[]; activeId: string | null }) {
  const [selectedId, setSelectedId] = useState(activeId ?? records[0]?.card.call_id)
  const record = records.find((item) => item.card.call_id === selectedId) ?? records[0]
  if (!record) return <p className="panel empty-message">В истории пока нет вызовов.</p>

  return (
    <div className="history-grid">
      <section className="panel">
        <PanelHeading icon={<History size={20} />} title="Завершённые вызовы" />
        <ul className="history-list">
          {records.map(({ card }) => (
            <li key={card.call_id}>
              <button
                type="button"
                onClick={() => setSelectedId(card.call_id)}
                aria-pressed={card.call_id === record.card.call_id}
              >
                <span>
                  <strong>Вызов № {card.call_id.slice(-4)}</strong>
                  <small>{dateFormat.format(new Date(card.created_at))}</small>
                </span>
                <ChevronRight size={17} />
              </button>
            </li>
          ))}
        </ul>
      </section>
      <div className="call-column">
        <section className="panel">
          <PanelHeading
            icon={<ClipboardCheck size={20} />}
            title="Карточка вызова"
            caption={`Вызов № ${record.card.call_id.slice(-4)}`}
          />
          <ZoneBadge zone={record.card.priority} />
          <dl className="card-details">
            <div>
              <dt>Адрес</dt>
              <dd>{record.card.contact.location ?? 'Не указан'}</dd>
            </div>
            <div>
              <dt>Номер для связи</dt>
              <dd>{record.card.contact.callback_phone ?? 'Не указан'}</dd>
            </div>
            <div>
              <dt>Симптомы и факты</dt>
              <dd>
                {record.card.facts
                  .map((fact) => `${factNames[fact.code] ?? fact.code}: ${formatFact(fact)}`)
                  .join(' · ') || 'Не указаны'}
              </dd>
            </div>
            <div>
              <dt>Протокол</dt>
              <dd>{record.snapshot.suggestion.protocol_version ?? 'Не указан'}</dd>
            </div>
            <div>
              <dt>Рекомендации для передачи</dt>
              <dd>{record.card.protocol_notes.join(' ') || 'Не указаны'}</dd>
            </div>
          </dl>
        </section>
        <Transcript snapshot={record.snapshot} evidence={null} />
        <CallScript snapshot={record.snapshot} archived />
      </div>
    </div>
  )
}

export function Workspace({
  snapshot,
  history,
  reviewed,
  playing,
  onTogglePlaying,
  onNextTurn,
  onConfirm,
  onFinish,
  onReset,
  onFailAnalysis,
}: {
  snapshot: CallDetail
  history: ArchivedCall[]
  reviewed: boolean
  playing: boolean
  onTogglePlaying: () => void
  onNextTurn: () => void
  onConfirm: (edit: TriageEdit) => void
  onFinish: () => void
  onReset: () => void
  onFailAnalysis: () => void
}) {
  const [view, setView] = useState<'call' | 'history'>('call')
  const [evidence, setEvidence] = useState<string | null>(null)
  const finished = snapshot.call.status !== 'active'
  const hasNext =
    !finished &&
    snapshot.questions.filter((item) => item.status === 'answered').length < demoTurns.length
  const priority =
    snapshot.analyzed_input_revision === snapshot.analysis_input_revision
      ? snapshot.suggestion.priority
      : null

  function showEvidence(id: string) {
    setEvidence(id)
    const segment = document.getElementById(`segment-${id}`)
    segment?.focus({ preventScroll: true })
    segment?.scrollIntoView({ block: 'nearest' })
  }

  return (
    <>
      <PageHeader
        title="Рабочее место диспетчера"
        description="Разговор с заявителем и карточка для передачи бригаде."
      />
      <div className="workspace-tabs" aria-label="Разделы вызова">
        <button type="button" aria-pressed={view === 'call'} onClick={() => setView('call')}>
          <PhoneCall size={17} /> Вызов
        </button>
        <button type="button" aria-pressed={view === 'history'} onClick={() => setView('history')}>
          <History size={17} /> История вызовов
        </button>
      </div>
      {view === 'history' ? (
        <HistoryView records={history} activeId={finished ? snapshot.call.id : null} />
      ) : (
        <>
          <section className="panel call-banner" aria-label="Текущий вызов">
            <div className="call-banner-title">
              <span className="call-banner-icon">
                <PhoneCall size={22} />
              </span>
              <div>
                <h2>Вызов № {snapshot.call.id.slice(-4)}</h2>
                <p>{callLabels[snapshot.call.status]} · Учебный звонок</p>
              </div>
            </div>
            <div className="call-actions">
              {finished ? (
                <button
                  type="button"
                  className="button button-secondary"
                  onClick={() => setView('history')}
                >
                  <ClipboardCheck size={17} /> Открыть карточку
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    className="button button-secondary"
                    onClick={onNextTurn}
                    disabled={!hasNext || playing}
                  >
                    Следующая реплика
                  </button>
                  <button
                    type="button"
                    className="button button-primary"
                    onClick={onTogglePlaying}
                    disabled={!hasNext}
                  >
                    {playing ? <Pause size={17} /> : <Play size={17} />}
                    {playing ? 'Пауза' : 'Запустить симуляцию'}
                  </button>
                </>
              )}
              <button
                type="button"
                className="icon-button"
                title="Сбросить учебный звонок"
                aria-label="Сбросить учебный звонок"
                onClick={onReset}
              >
                <RotateCcw size={17} />
              </button>
            </div>
          </section>
          <div className="call-grid">
            <div className="call-column">
              <Transcript snapshot={snapshot} evidence={evidence} />
              <FactList snapshot={snapshot} onEvidence={showEvidence} />
            </div>
            <div className="call-column">
              <CallScript snapshot={snapshot} />
              <section className="panel urgency-panel">
                <PanelHeading icon={<Sparkles size={20} />} title="Предварительная срочность" />
                <div role="status">
                  <ZoneBadge
                    zone={priority ?? 'unknown'}
                    label={priority ? undefined : analysisLabels[snapshot.suggestion.status]}
                  />
                </div>
                {snapshot.suggestion.reasons.map((reason) => (
                  <p className="analysis-reason" key={reason}>
                    {reason}
                  </p>
                ))}
                {!finished && snapshot.suggestion.status !== 'unavailable' && (
                  <button className="text-button" type="button" onClick={onFailAnalysis}>
                    Имитировать сбой ИИ
                  </button>
                )}
              </section>
              <DecisionForm
                key={snapshot.analysis_input_revision}
                snapshot={snapshot}
                reviewed={reviewed}
                onConfirm={onConfirm}
                onFinish={() => {
                  onFinish()
                  setView('history')
                }}
              />
            </div>
          </div>
        </>
      )}
    </>
  )
}
