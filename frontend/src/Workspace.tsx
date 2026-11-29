import { useLayoutEffect, useRef, useState } from 'react'
import { visiblePartials } from './audio/partials'
import type { PartialTranscripts } from './audio/partials'
import type { FormEvent } from 'react'
import {
  ArrowUpRight, AudioLines, Check, ChevronRight, ClipboardCheck, ClipboardList,
  Headphones, History, MessageCircleQuestion, Pause, PhoneCall, Play, RotateCcw,
  ShieldAlert, Sparkles, UserRound,
} from 'lucide-react'
import { demoTurns, priorityNames } from './demo'
import type { ArchivedCall } from './demo'
import { PageHeader, PanelHeading, ZoneBadge } from './Shell'
import { ReferenceSources } from './ReferenceSources'
import { questionSource } from './questionSources'
import { callReferenceReading, referenceSections } from './referenceSources'
import type { CallDetail, CallSummary, Fact, FactEdit, Priority, TriageEdit } from './types/contracts'
import { factNames, manualChecklist, factEditorValue, booleanFactCodes, canEditCallFacts, optionalFields, unresolvedQuestions, reportedSuspicionQuotes, cardReview } from './manualChecklist'

const dateFormat = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
const callLabels = { active: 'Активный вызов', completed: 'Вызов завершён', cancelled: 'Вызов отменён' }
const analysisLabels = {
  pending: 'Ожидание анализа',
  ready: 'Предварительная категория',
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
  if (typeof fact.value === 'object') return `${fact.value.systolic}/${fact.value.diastolic} мм рт. ст.`
  if (fact.unit === 'years') return `${fact.value} лет`
  return [fact.value, fact.unit].filter((value) => value != null).join(' ')
}

function Transcript({ snapshot, evidence, partials }: {
  snapshot: CallDetail; evidence: string | null; partials?: PartialTranscripts
}) {
  const transcriptRef = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  const evidenceRef = useRef(evidence)
  const live = partials ? visiblePartials(partials, snapshot) : {}
  const rows = [
    ...snapshot.transcript.map(segment => ({ ...segment, provisional: false })),
    ...Object.values(live).map(partial => ({
      ...partial, id: `partial-${partial.speaker}`, start_ms: partial.start_ms!, provisional: true,
    })),
  ].sort((left, right) => left.start_ms - right.start_ms)

  useLayoutEffect(() => {
    if (evidenceRef.current !== evidence) {
      evidenceRef.current = evidence
      if (evidence !== null) follow.current = false
      return
    }
    const list = transcriptRef.current
    if (list && follow.current) list.scrollTop = list.scrollHeight
  })

  return (
    <section className="panel transcript-panel">
      <PanelHeading icon={<AudioLines size={21} />} title="Транскрипция" caption="Реплики по ролям и времени" />
      <div className="transcript" ref={transcriptRef} onScroll={({ currentTarget: list }) => {
        follow.current = list.scrollHeight - list.scrollTop - list.clientHeight <= 32
      }} aria-label="Реплики звонка">
        {rows.map((segment) => {
          const caller = segment.speaker === 'caller'
          return (
            <article
              className={`segment ${caller ? 'segment-caller' : 'segment-dispatcher'} ${segment.provisional ? 'segment-provisional' : ''} ${evidence === segment.id ? 'highlighted' : ''}`}
              id={segment.provisional ? undefined : `segment-${segment.id}`} key={segment.id} tabIndex={segment.provisional ? undefined : -1}
            >
              <span className="segment-icon">{caller ? <UserRound size={16} /> : <Headphones size={16} />}</span>
              <div>
                <header><strong>{caller ? 'Заявитель' : 'Диспетчер'}</strong><time>{timestamp(segment.start_ms)}</time></header>
                <p>{segment.text}</p>
                {segment.provisional && <small>Распознаётся…</small>}
              </div>
            </article>
          )
        })}
      </div>
    </section>
  )
}

function InlineFact({ snapshot, code, busy, onSave, onOpen }: {
  snapshot: CallDetail
  code: string
  busy: boolean
  onSave: (code: string, body: FactEdit) => Promise<boolean>
  onOpen: () => void
}) {
  const fact = snapshot.facts.find(item => item.code === code)
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const bool = booleanFactCodes.has(code)
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setError('')
    try {
      let parsed: FactEdit['value'] = null
      if (value.trim()) {
        if (bool) {
          if (!['true', 'false'].includes(value)) throw Error('Выберите Да или Нет')
          parsed = value === 'true'
        } else if (code === 'blood_pressure') {
          const parts = value.split('/').map(Number)
          if (parts.length !== 2 || parts.some(x => !Number.isInteger(x) || x <= 0)) throw Error('Введите два числа через /')
          parsed = { systolic: parts[0], diastolic: parts[1] }
        } else {
          parsed = Number(value)
          if (!Number.isInteger(parsed) || parsed < 0) throw Error('Введите целое неотрицательное число')
        }
      }
      if (await onSave(code, { expected_revision: snapshot.revision, status: parsed === null ? 'unknown' : 'known', value: parsed, reason: reason.trim() || 'Ручное уточнение диспетчером' })) setEditing(false)
      else setError('Не удалось сохранить. Проверьте соединение и актуальность данных.')
    } catch (e) { setError(String(e)) }
  }
  return editing ? <form className="inline-fact-form" onSubmit={submit}>
    {bool ? <select aria-label={factNames[code]} value={value} onChange={event => setValue(event.target.value)}><option value="">Неизвестно</option><option value="true">Да</option><option value="false">Нет</option></select>
      : <input aria-label={factNames[code]} value={value} onChange={event => setValue(event.target.value)} placeholder={code === 'blood_pressure' ? 'число/число' : 'Число или пусто'} />}
    <input aria-label="Причина уточнения" placeholder="Причина (необязательно)" maxLength={500} value={reason} onChange={event => setReason(event.target.value)} />
    <div className="call-actions"><button type="submit" className="evidence-link" disabled={busy}>Сохранить</button><button type="button" className="text-button" disabled={busy} onClick={() => setEditing(false)}>Отмена</button></div>
    {error && <small role="alert" className="form-error">{error}</small>}
  </form> : <button className="evidence-link" type="button" disabled={busy} aria-label={`Исправить: ${factNames[code]}`} onClick={() => {onOpen(); setValue(factEditorValue(fact)); setReason(''); setError(''); setEditing(true)}}>Изменить</button>
}

function CallScript({ snapshot, archived = false, connected = false, onSaveFact, busy = false }: {
  snapshot: CallDetail
  archived?: boolean
  connected?: boolean
  onSaveFact?: (code: string, body: FactEdit) => Promise<boolean>
  busy?: boolean
}) {
  const [showAdditional, setShowAdditional] = useState(false)
  const editable = canEditCallFacts(snapshot.call.status, archived, !!onSaveFact)
  const hasCurrentScript = snapshot.scenario_id != null && snapshot.scenario_version != null && snapshot.script_steps.length > 0 && snapshot.questions.length > 0 && snapshot.analyzed_input_revision === snapshot.analysis_input_revision && snapshot.analyzed_transcript_revision === snapshot.transcript_revision
  const source = hasCurrentScript ? questionSource(snapshot.scenario_id, snapshot.scenario_version) : null
  const reading = callReferenceReading(source?.id ?? null, snapshot.transcript)
  const questions = connected && !archived ? unresolvedQuestions(snapshot.questions, snapshot.facts) : snapshot.questions
  const next = questions.find(item => item.status !== 'answered')
  const fields = manualChecklist(snapshot.facts, snapshot.transcript, hasCurrentScript ? snapshot.questions.map(q => q.fact_code) : [], showAdditional)
  const review = cardReview(snapshot.facts, hasCurrentScript ? snapshot.questions.map(q => q.fact_code) : [])
  const ambiguousField = fields.find(field => field.ambiguous.length)
  const suspicion = reportedSuspicionQuotes(snapshot.transcript)
  const live = snapshot.call.status === 'active' && !archived
  return <>
    {connected && <section className="panel script-panel call-fields-panel">
      <PanelHeading icon={<ClipboardList size={21} />} title="Поля вызова" caption="Проверка и уточнение данных" />
      <div className="reply-note" role="status">
        <strong>Учебная оценка заполнения карточки</strong>
        <p><ZoneBadge zone={review.zone} label={review.zone === 'red' ? 'Противоречия в данных' : review.zone === 'yellow' ? 'Требуется уточнение' : 'Поля заполнены диспетчером'} /></p>
        <p>Введено или проверено вручную: {review.checked} из {review.total}.</p>
        {review.conflicts.length > 0 && <p>Противоречия: {review.conflicts.join(', ')}.</p>}
        {review.missing.length > 0 && <p>Не заполнено: {review.missing.join(', ')}.</p>}
        {review.unverified.length > 0 && <p>Проверить извлечённые данные: {review.unverified.join(', ')}.</p>}
        <p>Оценка качества данных. Клиническую срочность определяет диспетчер.</p>
      </div>
      {!editable && <p className="analysis-reason">{snapshot.call.status === 'cancelled' ? 'Вызов отменён. Поля доступны только для просмотра. Начните новый вызов для ввода данных.' : snapshot.call.status === 'completed' || archived ? 'Карточка сохранена. Поля доступны только для просмотра.' : 'Редактирование недоступно в этом режиме.'}</p>}
      {editable && <><p className="analysis-reason">Поля можно изменять и после остановки аудио, до сохранения или отмены вызова.</p><button type="button" className="button button-secondary fact-expand" aria-expanded={showAdditional} onClick={() => setShowAdditional(value => !value)}>{showAdditional ? 'Скрыть незаполненные дополнительные поля' : 'Показать дополнительные поля'}</button></>}
      <ul className="fact-list inline-facts">
        {fields.map(item => <li key={item.code}>
          <span>{item.label}</span>
          <strong>{item.fact?.status === 'known' ? formatFact(item.fact) : item.status}{item.fact?.status === 'known' && <small>{item.status}</small>}{item.ambiguous.map((entry, index) => <small className="ambiguous-quote" key={`${entry.id}-${index}`}>В записи: «{entry.text}»</small>)}</strong>
          {editable && onSaveFact && <InlineFact key={`${snapshot.call.id}:${item.code}`} snapshot={snapshot} code={item.code} busy={busy} onSave={onSaveFact} onOpen={() => {if (optionalFields.has(item.code)) setShowAdditional(true)}} />}
        </li>)}
      </ul>
    </section>}
    <section className="panel script-panel call-hints-panel">
      <PanelHeading icon={<MessageCircleQuestion size={21} />} title={archived ? 'Протокол разговора' : 'Подсказки диспетчеру'} caption={connected ? 'Незаполненные поля учебного шаблона; порядок не определяет срочность' : 'Порядок уточнений'} />
      {connected && live && ambiguousField && <div className="reply-note"><strong>{ambiguousField.code === 'age' ? 'Сколько полных лет человеку?' : 'Повторите, пожалуйста, оба числа давления.'}</strong><p>В записи: «{ambiguousField.ambiguous[0].text}»</p></div>}
      {connected && live && suspicion.length > 0 && <div className="reply-note"><strong>Какое заболевание подозревает заявитель?</strong><p>Уточните формулировку: «{suspicion[suspicion.length - 1].text}»</p></div>}
      {connected && hasCurrentScript && <div className="reply-note" role="status">
        <strong>{source?.title ?? 'Учебный список вопросов'}</strong>
        <p>Сведения из карточки вызова</p>
        <ul className="hint-fact-summary">{snapshot.facts.filter(fact => fact.status === 'known').map(fact => <li key={fact.code}>{factNames[fact.code] ?? fact.code} — {formatFact(fact)}{fact.source === 'ai' ? ' (проверить)' : ''}</li>)}</ul>
        <p>Осталось уточнить по шаблону: {questions.length}.</p>
        {source && <details className="analysis-reason"><summary>Источник и версия шаблона</summary><p>{source.protocolVersion}{source.sourceFile ? ` · ${source.sourceFile}` : ' · авторский учебный шаблон'}</p>{source.sourceSha256 && <p>SHA-256: <code>{source.sourceSha256}</code></p>}</details>}
      </div>}
      {connected && !live && !hasCurrentScript ? <p>Для этого вызова вопросы по шаблону не сформированы.</p> : connected && !hasCurrentScript ? <div className="reply-note" role="status">
        <strong>{snapshot.suggestion.status === 'unavailable' ? 'Анализ недоступен' : snapshot.suggestion.status === 'pending' || snapshot.analyzed_input_revision !== snapshot.analysis_input_revision || snapshot.analyzed_transcript_revision !== snapshot.transcript_revision ? 'Ожидание актуального анализа' : 'Подходящий учебный шаблон не найден'}</strong>
        {snapshot.analyzed_input_revision === snapshot.analysis_input_revision && snapshot.analyzed_transcript_revision === snapshot.transcript_revision && snapshot.suggestion.status !== 'pending' && snapshot.suggestion.reasons.map((reason, index) => <p key={index}>{reason}</p>)}
        {live && !ambiguousField && <p>«Повторите, пожалуйста, что именно беспокоит человека сейчас?»</p>}
      </div> : <ol className="script-list">
        {questions.length === 0 && <li>Все поля выбранного шаблона заполнены. Проверьте значения.</li>}
        {questions.map((question, index) => {
          const current = question.id === next?.id && snapshot.call.status === 'active'
          return <li className={current ? 'script-current' : undefined} key={question.id} aria-current={current ? 'step' : undefined}>
            <span className="step-number">{question.status === 'answered' ? <Check size={15} /> : index + 1}</span>
            <div>{current && <small>Следующее незаполненное поле</small>}<strong>{question.text}</strong>{question.status === 'needs_review' && <small>Проверьте противоречие</small>}</div>
          </li>
        })}
      </ol>}
      {connected && live && reading.materials.length > 0 && <div className="hint-references">
        <h3>Дополнительные вопросы из учебных материалов</h3>
        {reading.materials.map(material => <div className="reply-note" key={material.filename}>
          <strong>«{material.title}»</strong>
          <ul className="hint-fact-summary">{material.questions.map(question => <li key={question}>{question}</li>)}</ul>
          <details className="analysis-reason"><summary>Источник</summary><p>{material.filename} · архив команды · раздел «Скрипт разговора — ключевые вопросы»</p><code>{material.sha256}</code></details>
        </div>)}
      </div>}
      {connected && reading.documents.length > 0 && <div className="hint-references">
        <h3>Документы по упоминаниям заявителя</h3>
        {reading.documents.map(document => <div className="reply-note" key={document.id}>
          <strong>{document.title}</strong>
          <p>{document.year} · {document.filename}</p>
          {referenceSections[document.id]?.map(section => <p key={section.page}>{section.title} — стр. {section.page}</p>)}
        </div>)}
        <p className="analysis-reason"><a href="https://cr.minzdrav.gov.ru/clin-rec" target="_blank" rel="noopener noreferrer">Открыть каталог клинических рекомендаций</a></p>
      </div>}
    </section>
    {connected && !archived && <ReferenceSources />}
  </>
}

function FactList({ snapshot, onEvidence }: { snapshot: CallDetail; onEvidence: (id: string) => void }) {
  const suspicion = reportedSuspicionQuotes(snapshot.transcript)
  return (
    <section className="panel call-facts-panel">
      <PanelHeading icon={<ClipboardList size={20} />} title="Факты вызова" caption="Проверка по репликам" />
      <ul className="fact-list">
        {snapshot.facts.length === 0 && suspicion.length === 0 && <li><span>{snapshot.call.status === 'active' ? 'Пока нет извлечённых фактов. Проверьте расшифровку и уточните сведения у заявителя.' : 'На момент закрытия вызова факты не были зафиксированы.'}</span></li>}
        {snapshot.facts.map((fact) => (
          <li key={fact.code}>
            <span>{factNames[fact.code] ?? fact.code}</span><strong>{formatFact(fact)}</strong>
            {fact.evidence_segment_ids.map((id) => {
              const segment = snapshot.transcript.find((entry) => entry.id === id)
              return segment && (
                <button className="evidence-link" type="button" key={id}
                  aria-label={`К реплике: ${factNames[fact.code] ?? fact.code}`} onClick={() => onEvidence(id)}>
                  {timestamp(segment.start_ms)} <ArrowUpRight size={13} />
                </button>
              )
            })}
          </li>
        ))}
        {suspicion.map(segment => <li key={`suspicion-${segment.id}`}>
          <span>Подозрение со слов заявителя</span><strong>«{segment.text}»<small>Уточнить формулировку</small></strong>
          <button className="evidence-link" type="button" onClick={() => onEvidence(segment.id)}>{timestamp(segment.start_ms)} <ArrowUpRight size={13} /></button>
        </li>)}
      </ul>
    </section>
  )
}

function DecisionForm({ snapshot, reviewed, onConfirm, onFinish, connected = false, manualOverride = '', onManualOverrideChange, busy = false }: {
  snapshot: CallDetail
  reviewed: boolean
  onConfirm: (edit: TriageEdit) => void
  onFinish: () => void
  connected?: boolean
  manualOverride?: string
  onManualOverrideChange?: (value: string) => void
  busy?: boolean
}) {
  const [priority, setPriority] = useState<Priority | ''>('')
  const [reason, setReason] = useState('')
  const decision = snapshot.decision
  const active = snapshot.call.status === 'active'

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!priority || !reason.trim() || !active) return
    onConfirm({ expected_revision: snapshot.revision, reviewed_analysis_revision: snapshot.analysis_revision, priority, reason: reason.trim() })
  }

  return (
    <section className="panel">
      <PanelHeading icon={<ClipboardCheck size={21} />} title="Решение диспетчера" />
      {!active && !decision && <p className="analysis-reason">{snapshot.call.status === 'cancelled' ? 'Вызов отменён до подтверждения решения. Карточка не создана.' : 'В карточке отсутствует сохранённое решение.'}</p>}
      {decision && (
        <div className={`decision-feedback zone-${reviewed ? 'green' : 'yellow'}`} role="status">
          {reviewed ? <Check size={17} /> : <ShieldAlert size={17} />}
          <div><strong>{reviewed ? 'Решение подтверждено' : 'Данные изменились. Перепроверьте решение.'}</strong><p>{priorityNames[decision.priority]} · {decision.reason}</p></div>
        </div>
      )}
      {active && (
        <form className="decision-form" onSubmit={submit}>
          <label>Срочность
            <select required value={priority} onChange={(event) => setPriority(event.target.value as Priority | '')}>
              <option value="" disabled>Выберите срочность</option>
              <option value="green">Зелёная</option><option value="yellow">Жёлтая</option><option value="red">Красная</option>
            </select>
          </label>
          <label>Причина решения
            <textarea value={reason} onChange={(event) => setReason(event.target.value)} required maxLength={500} rows={2} placeholder="Кратко укажите основание" />
          </label>
          <button className="button button-secondary" disabled={busy || !priority || !reason.trim()} type="submit"><Check size={17} /> Подтвердить решение</button>
          {connected && <>
            <label>Причина ручного завершения
              <textarea value={manualOverride} onChange={event => onManualOverrideChange?.(event.target.value)} maxLength={500} rows={2} placeholder="Укажите основание сохранения учебной карточки" />
            </label>
            <p className="analysis-reason">{snapshot.speech_status === 'open' || snapshot.speech_status === 'draining' ? 'Сначала остановите аудио и дождитесь завершения обработки.' : 'Проверьте факты и контакты, подтвердите решение, затем сохраните карточку.'}</p>
          </>}
          <button className="button button-primary" disabled={busy || !reviewed || (connected && (!manualOverride.trim() || !['complete', 'failed'].includes(snapshot.speech_status)))} type="button" onClick={onFinish}><ClipboardCheck size={17} /> Сохранить карточку вызова</button>
        </form>
      )}
    </section>
  )
}

function CompletedHistory({ records, activeId, connected = false }: { records: ArchivedCall[]; activeId: string | null; connected?: boolean }) {
  const [selectedId, setSelectedId] = useState(activeId ?? records[0]?.card.call_id)
  const record = records.find((item) => item.card.call_id === selectedId) ?? records[0]
  if (!record) return <p className="panel empty-message">Пока нет сохранённых карточек завершённых вызовов.</p>

  return (
    <div className="history-grid">
      <section className="panel">
        <PanelHeading icon={<History size={20} />} title="Завершённые вызовы" />
        <ul className="history-list">{records.map(({ card }) => (
          <li key={card.call_id}>
            <button type="button" onClick={() => setSelectedId(card.call_id)} aria-pressed={card.call_id === record.card.call_id}>
              <span><strong>Вызов № {card.call_id.slice(-4)}</strong><small>{dateFormat.format(new Date(card.created_at))}</small></span>
              <ChevronRight size={17} />
            </button>
          </li>
        ))}</ul>
      </section>
      <div className="call-column">
        <section className="panel">
          <PanelHeading icon={<ClipboardCheck size={20} />} title="Карточка вызова" caption={`Вызов № ${record.card.call_id.slice(-4)}`} />
          <ZoneBadge zone={record.card.priority} />
          <dl className="card-details">
            <div><dt>Адрес</dt><dd>{record.card.contact.location ?? 'Не указан'}</dd></div>
            <div><dt>Номер для связи</dt><dd>{record.card.contact.callback_phone ?? 'Не указан'}</dd></div>
            <div><dt>Симптомы и факты</dt><dd>{record.card.facts.map((fact) => `${factNames[fact.code] ?? fact.code}: ${formatFact(fact)}`).join(' · ') || 'Не указаны'}</dd></div>
            <div><dt>Протокол</dt><dd>{record.snapshot.suggestion.protocol_version ?? 'Не указан'}</dd></div>
            <div><dt>Рекомендации для передачи</dt><dd>{record.card.protocol_notes.join(' ') || 'Не указаны'}</dd></div>
          </dl>
        </section>
        <Transcript snapshot={record.snapshot} evidence={null} />
        <CallScript snapshot={record.snapshot} archived connected={connected} />
      </div>
    </div>
  )
}

function HistoryView({ records, cancelled, activeId, connected, loading, error, onRefresh }: {
  records: ArchivedCall[]
  cancelled: CallSummary[]
  activeId: string | null
  connected: boolean
  loading: boolean
  error: string
  onRefresh?: () => void
}) {
  return <>
    {connected && <section className="panel">
      <PanelHeading icon={<History size={20} />} title="История вызовов" caption="Карточки завершённых звонков и отдельно отменённые вызовы" />
      {onRefresh && <button className="button button-secondary" disabled={loading} type="button" onClick={onRefresh}>{loading ? 'Загрузка…' : 'Обновить историю'}</button>}
      {error && <p role="alert" className="form-error">{error}</p>}
    </section>}
    <CompletedHistory records={records} activeId={activeId} connected={connected} />
    {connected && <section className="panel">
      <PanelHeading icon={<History size={20} />} title="Отменённые вызовы" caption="Без итоговой карточки; последние 20" />
      {cancelled.length ? <ul className="history-list">{cancelled.map(call => <li key={call.id}>
        <strong>Вызов № {call.id.slice(-4)}</strong> · {dateFormat.format(new Date(call.started_at))} · Отменён
      </li>)}</ul> : <p className="empty-message">Нет отменённых вызовов.</p>}
    </section>}
  </>
}

export function Workspace({ snapshot, partials, history, reviewed, playing, onTogglePlaying, onNextTurn, onConfirm, onFinish, onReset, onFailAnalysis, connected = false, onRetryAnalysis, retryBusy = false, onSaveFact, controlledView, onViewChange, cancelled = [], historyLoading = false, historyError = '', onRefreshHistory, manualOverride, onManualOverrideChange }: {
  snapshot: CallDetail | null
  partials?: PartialTranscripts
  history: ArchivedCall[]
  reviewed: boolean
  playing: boolean
  onTogglePlaying: () => void
  onNextTurn: () => void
  onConfirm: (edit: TriageEdit) => void
  onFinish: () => void
  onReset: () => void
  onFailAnalysis: () => void
  connected?: boolean
  onRetryAnalysis?: () => void
  retryBusy?: boolean
  onSaveFact?: (code: string, body: FactEdit) => Promise<boolean>
  controlledView?: 'call' | 'history'
  onViewChange?: (view: 'call' | 'history') => void
  cancelled?: CallSummary[]
  historyLoading?: boolean
  historyError?: string
  onRefreshHistory?: () => void
  manualOverride?: string
  onManualOverrideChange?: (value: string) => void
}) {
  const [internalView, setInternalView] = useState<'call' | 'history'>('call')
  const view = controlledView ?? internalView
  function setView(next: 'call' | 'history') {
    if (onViewChange) onViewChange(next)
    else setInternalView(next)
  }
  const [evidence, setEvidence] = useState<string | null>(null)
  const finished = snapshot?.call.status !== 'active'
  const hasNext = !!snapshot && !finished && snapshot.questions.filter((item) => item.status === 'answered').length < demoTurns.length

  function showEvidence(id: string) {
    setEvidence(id)
    const segment = document.getElementById(`segment-${id}`)
    segment?.focus({ preventScroll: true })
    segment?.scrollIntoView({ block: 'nearest' })
  }

  return (
    <>
      <PageHeader title="Рабочее место диспетчера" description="Разговор с заявителем и карточка для передачи бригаде." />
      <div className="workspace-tabs" aria-label="Разделы вызова">
        <button type="button" aria-pressed={view === 'call'} onClick={() => setView('call')}><PhoneCall size={17} /> Вызов</button>
        <button type="button" aria-pressed={view === 'history'} onClick={() => setView('history')}><History size={17} /> История вызовов</button>
      </div>
      {view === 'history' ? (
        <HistoryView records={history} cancelled={cancelled} activeId={finished ? snapshot?.call.id ?? null : null} connected={connected} loading={historyLoading} error={historyError} onRefresh={onRefreshHistory} />
      ) : !snapshot ? <p className="panel empty-message">Начните новый вызов.</p> : (
        <>
          <section className="panel call-banner" aria-label="Текущий вызов">
            <div className="call-banner-title">
              <span className="call-banner-icon"><PhoneCall size={22} /></span>
              <div><h2>Вызов № {snapshot.call.id.slice(-4)}</h2><p>{callLabels[snapshot.call.status]}</p></div>
            </div>
            <div className="call-actions">
              {finished ? (
                <button type="button" className="button button-secondary" onClick={() => setView('history')}><ClipboardCheck size={17} /> {snapshot.call.status === 'completed' ? 'Открыть карточку' : 'Открыть историю'}</button>
              ) : !connected ? (
                <>
                  <button type="button" className="button button-secondary" onClick={onNextTurn} disabled={!hasNext || playing}>Следующая реплика</button>
                  <button type="button" className="button button-primary" onClick={onTogglePlaying} disabled={!hasNext}>
                    {playing ? <Pause size={17} /> : <Play size={17} />}{playing ? 'Пауза' : 'Запустить симуляцию'}
                  </button>
                </>
              ) : <span>Аудио: {snapshot.speech_status}</span>}
              {!connected && <button type="button" className="icon-button" title="Сбросить учебный звонок" aria-label="Сбросить учебный звонок" onClick={onReset}><RotateCcw size={17} /></button>}
            </div>
          </section>
          <div className={`call-grid${connected ? ' call-grid-live' : ''}`}>
            <div className="call-column call-transcript-column">
              <Transcript key={snapshot.call.id} snapshot={snapshot} evidence={evidence} partials={partials} />
              <FactList snapshot={snapshot} onEvidence={showEvidence} />
            </div>
            <div className="call-column call-controls-column">
              <CallScript key={snapshot.call.id} snapshot={snapshot} connected={connected} onSaveFact={onSaveFact} busy={retryBusy} />
              <section className="panel urgency-panel">
                <PanelHeading icon={<Sparkles size={20} />} title="Предварительная срочность" />
                <div role="status"><ZoneBadge zone={snapshot.suggestion.priority ?? "unknown"} label={snapshot.suggestion.priority ? undefined : "Категория не подтверждена"} /></div>
                <p className="analysis-reason">Анализ: {analysisLabels[snapshot.suggestion.status]}</p>
                {connected && !snapshot.suggestion.priority && <p className="analysis-reason">Автоматическая клиническая категория не настроена. Доступно решение диспетчера.</p>}
                {connected && <p className="analysis-reason">Обработано: {snapshot.analyzed_input_revision ?? '—'} / {snapshot.analysis_input_revision}</p>}
                {connected && !finished && snapshot.analysis_input_revision > 0 && ['pending', 'unavailable'].includes(snapshot.suggestion.status) && onRetryAnalysis && (
                  <button className="button button-secondary" disabled={retryBusy} type="button" onClick={onRetryAnalysis}>Повторить анализ</button>
                )}
                {snapshot.suggestion.reasons.map((reason) => <p className="analysis-reason" key={reason}>{reason}</p>)}
                {!connected && !finished && snapshot.suggestion.status !== 'unavailable' && (
                  <button className="text-button" type="button" onClick={onFailAnalysis}>Имитировать сбой ИИ</button>
                )}
              </section>
              <div className="call-decision-panel"><DecisionForm key={snapshot.call.id} snapshot={snapshot} reviewed={reviewed} onConfirm={onConfirm} connected={connected} manualOverride={manualOverride} onManualOverrideChange={onManualOverrideChange} busy={retryBusy} onFinish={() => {
                onFinish()
                if (!connected) setView('history')
              }} /></div>
            </div>
          </div>
        </>
      )}
    </>
  )
}
