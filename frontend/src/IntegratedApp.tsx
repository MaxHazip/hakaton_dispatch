import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Activity, ArrowRight } from 'lucide-react'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { Shell } from './Shell'
import { StressPage } from './Stress'
import { Workspace } from './Workspace'
import { SupervisorPage } from './Supervisor'
import type { DemoRoster } from './demoRoster'
import LiveDemo from './LiveDemo'
import { factNames, factEditorValue } from './manualChecklist'
import type { ArchivedCall } from './demo'
import type { CallCard, CallDetail, CallPage, CallSummary, Dashboard, FactEdit, LoginResponse, PersonalStress, StressHistory, TriageEdit } from './types/contracts'

async function api<T>(path: string, token = '', method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch(`/api/v1${path}`, { method, cache: 'no-store', headers: {
    ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
  }, ...(body !== undefined ? { body: JSON.stringify(body) } : {}) })
  const data = await response.json()
  if (!response.ok) throw Error(data.error?.message ?? `HTTP ${response.status}`)
  return data as T
}

function Login({ onLogin }: { onLogin: (session: LoginResponse) => void }) {
  const [login, setLogin] = useState('dispatcher1'), [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false), [error, setError] = useState('')
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError('')
    try { onLogin(await api<LoginResponse>('/auth/login', '', 'POST', { login, password })) }
    catch (e) { setError(String(e)) } finally { setPassword(''); setBusy(false) }
  }
  return <main className="login-shell">
    <section className="login-visual"><div className="app-brand"><span><Activity size={24} /></span><div><strong>Диспетчерская</strong><small>Учебный прототип</small></div></div><div className="login-intro"><h1>Рабочее место диспетчера</h1><p>Вызовы, поддержка разговора и состояние смены.</p></div></section>
    <section className="login-form-wrap panel"><form className="login-form" onSubmit={submit}>
      <div><h2>Вход в диспетчерскую</h2><p>Используйте учётные данные, созданные seed_demo.</p></div>
      <label>Логин<input value={login} autoComplete="username" required onChange={e => setLogin(e.target.value)} /></label>
      <label>Пароль<input value={password} autoComplete="current-password" required type="password" onChange={e => setPassword(e.target.value)} /></label>
      {error && <p role="alert" className="form-error">{error}</p>}
      <button className="button button-primary" disabled={busy} type="submit">Войти <ArrowRight size={17} /></button>
    </form></section>
  </main>
}

function FactEditor({ detail, onSave, initialCode }: { detail: CallDetail; onSave: (code: string, body: FactEdit) => void; initialCode: string }) {
  const lookup = (code: string) => factEditorValue(detail.facts.find(fact => fact.code === code))
  const [code, setCode] = useState(initialCode), [value, setValue] = useState(() => lookup(initialCode)), [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const bool = ['dizziness', 'chest_pain', 'shortness_of_breath', 'loss_of_consciousness'].includes(code)
  function submit(event: FormEvent) {
    event.preventDefault(); setError('')
    try {
      let parsed: FactEdit['value'] = null
      if (value.trim()) {
        if (bool) { if (!['true','false'].includes(value)) throw Error('Выберите Да или Нет'); parsed = value === 'true' }
        else if (code === 'blood_pressure') {
          const parts = value.split('/').map(Number)
          if (parts.length !== 2 || parts.some(x => !Number.isInteger(x) || x <= 0)) throw Error('Введите пару чисел через /')
          parsed = { systolic: parts[0], diastolic: parts[1] }
        } else { parsed = Number(value); if (!Number.isInteger(parsed) || parsed < 0) throw Error('Введите целое число') }
      }
      onSave(code, { expected_revision: detail.revision, status: parsed === null ? 'unknown' : 'known', value: parsed, reason })
    } catch (e) { setError(String(e)) }
  }
  return <form id="fact-editor" className="panel decision-form" onSubmit={submit}><h3>Ручное исправление факта</h3>
    <label>Поле<select value={code} onChange={e => {setCode(e.target.value); setValue(lookup(e.target.value)); setReason('')}}>{Object.entries(factNames).map(([c, label]) => <option key={c} value={c}>{label}</option>)}</select></label>
    <label>Значение{bool ? <select value={value} onChange={e => setValue(e.target.value)}><option value="">Неизвестно</option><option value="true">Да</option><option value="false">Нет</option></select> : <input value={value} onChange={e => setValue(e.target.value)} placeholder={code === 'blood_pressure' ? 'число/число' : 'Целое число или пусто'} />}</label>
    <label>Причина<input required maxLength={500} value={reason} onChange={e => setReason(e.target.value)} /></label>
    {error && <p role="alert">{error}</p>}
    <button className="button button-secondary" type="submit">Сохранить факт</button>
  </form>
}

function Dispatcher({ session, onLogout }: { session: LoginResponse; onLogout: () => void }) {
  const token = session.access_token
  const [detail, setDetail] = useState<CallDetail | null>(null), [history, setHistory] = useState<ArchivedCall[]>([])
  const [view, setView] = useState<'call' | 'history'>('call')
  const [cancelled, setCancelled] = useState<CallSummary[]>([])
  const [historyLoading, setHistoryLoading] = useState(false), [historyError, setHistoryError] = useState('')
  const historyRequest = useRef(0)
  const [stress, setStress] = useState<PersonalStress | null>(null), [points, setPoints] = useState<StressHistory['points']>([])
  const [error, setError] = useState(''), [busy, setBusy] = useState(false)
  const [override, setOverride] = useState(''), [location, setLocation] = useState(''), [phone, setPhone] = useState('')
  const [editField, setEditField] = useState<{code: string; selection: number} | null>(null)
  const [contactOpen, setContactOpen] = useState(false)
  const shield = useLocation().pathname.endsWith('/shield')
  async function loadHistory() {
    const request = ++historyRequest.current
    setHistoryLoading(true); setHistoryError('')
    try {
      const [page, cancelledPage] = await Promise.all([
        api<CallPage>('/calls?status=completed&limit=20', token),
        api<CallPage>('/calls?status=cancelled&limit=20', token),
      ])
      const records = await Promise.allSettled(page.items.map(async call => ({
        snapshot: await api<CallDetail>(`/calls/${call.id}`, token),
        card: await api<CallCard>(`/calls/${call.id}/card`, token),
      })))
      if (request !== historyRequest.current) return
      setHistory(records.flatMap(record => record.status === 'fulfilled' ? [record.value] : []))
      setCancelled(cancelledPage.items)
      if (records.some(record => record.status === 'rejected')) setHistoryError('Часть сохранённых карточек не удалось загрузить. Повторите запрос.')
    } catch (e) {
      if (request === historyRequest.current) setHistoryError(String(e))
    } finally {
      if (request === historyRequest.current) setHistoryLoading(false)
    }
  }
  useEffect(() => {
    let active = true
    const load = async () => {
      try {
        const page = await api<CallPage>('/calls?status=active', token)
        if (page.items[0] && active) {
          const snapshot = await api<CallDetail>(`/calls/${page.items[0].id}`, token)
          if (active) setDetail(old => old?.call.id === snapshot.call.id && old.revision > snapshot.revision ? old : snapshot)
        }
      } catch (e) { if (active) setError(String(e)) }
    }
    void load(); return () => { active = false }
  }, [token])
  const callId = detail?.call.id
  const callStatus = detail?.call.status
  useEffect(() => { void loadHistory(); return () => { historyRequest.current++ } }, [token, view, callStatus])
  useEffect(() => { setOverride(''); setEditField(null); setContactOpen(false) }, [callId])
  useEffect(() => {
    if (!callId || callStatus !== 'active') return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    async function tick() {
      try {
        const next = await api<CallDetail>(`/calls/${callId}`, token)
        if (!stopped) setDetail(old => old?.call.id === next.call.id && next.revision >= old.revision ? next : old)
      } catch (e) { if (!stopped) setError(String(e)) }
      if (!stopped) timer = setTimeout(tick, 1500)
    }
    timer = setTimeout(tick, 1500)
    return () => { stopped = true; clearTimeout(timer) }
  }, [callId, callStatus, token])
  useEffect(() => {
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    async function tick() {
      try {
        const current = await api<PersonalStress>('/stress/me', token)
        const series = current.shift_id ? await api<StressHistory>(`/stress/me/history?shift_id=${current.shift_id}`, token) : null
        if (!stopped) {setStress(current); setPoints(series?.points ?? [])}
      } catch (e) { if (!stopped) setError(String(e)) }
      if (!stopped) timer = setTimeout(tick, 5000)
    }
    void tick(); return () => { stopped = true; clearTimeout(timer) }
  }, [token])
  useEffect(() => { setLocation(detail?.contact.location ?? ''); setPhone(detail?.contact.callback_phone ?? '') }, [detail?.call.id, detail?.contact.location, detail?.contact.callback_phone])
  async function update(path: string, body: unknown) {
    if (!detail || busy) return
    setBusy(true); setError('')
    try { const next = await api<CallDetail>(`/calls/${detail.call.id}${path}`, token, 'PATCH', body); setDetail(old => old?.call.id === next.call.id && next.revision >= old.revision ? next : old) }
    catch (e) { setError(String(e)) } finally { setBusy(false) }
  }
  async function finish() {
    if (!detail || busy) return
    if (!override.trim()) { setError('Введите причину ручного завершения'); return }
    setBusy(true); setError('')
    try {
      const card = await api<CallCard>(`/calls/${detail.call.id}/finish`, token, 'POST', { expected_revision: detail.revision, manual_override_reason: override })
      const next = await api<CallDetail>(`/calls/${detail.call.id}`, token)
      setDetail(next); setHistory(old => [{card, snapshot: next}, ...old.filter(record => record.card.call_id !== card.call_id)]); setOverride(''); setView('history')
    } catch (e) { setError(String(e)) } finally { setBusy(false) }
  }
  async function retryAnalysis() {
    if (!detail || busy) return
    setBusy(true); setError('')
    try {
      const next = await api<CallDetail>(`/calls/${detail.call.id}/analysis/retry`, token, 'POST', { expected_revision: detail.revision })
      setDetail(old => old?.call.id === next.call.id && next.revision >= old.revision ? next : old)
    } catch (e) { setError(String(e)) } finally { setBusy(false) }
  }
  const reviewed = detail?.decision != null && detail.decision.reviewed_analysis_revision === detail.analysis_revision
  function openFactEditor(code: string) {
    setContactOpen(false)
    setEditField(previous => ({ code, selection: (previous?.selection ?? 0) + 1 }))
  }
  return <Shell user={session.user} stress={stress?.current ?? undefined} connected onLogout={onLogout}>
    {error && <p className="panel form-error" role="alert">{error}</p>}
    <div hidden={shield}>
      <div hidden={view === 'history'}><LiveDemo token={token} detail={detail} setDetail={setDetail} /></div>
      <Workspace snapshot={detail} history={history} cancelled={cancelled} historyLoading={historyLoading} historyError={historyError} onRefreshHistory={() => void loadHistory()} controlledView={view} onViewChange={setView} reviewed={reviewed} playing={false} connected onTogglePlaying={() => {}} onNextTurn={() => {}} onReset={() => {}} onFailAnalysis={() => {}} onConfirm={(edit: TriageEdit) => void update('/triage', edit)} onFinish={() => void finish()} onRetryAnalysis={() => void retryAnalysis()} retryBusy={busy} onEditFact={openFactEditor} manualOverride={override} onManualOverrideChange={setOverride} />
      {view === 'call' && detail?.call.status === 'active' && <>
        <div className="call-actions">
          <button className="button button-secondary" type="button" onClick={() => {setEditField(null); setContactOpen(value => !value)}}>Контакты</button>
          <button className="button button-secondary" type="button" onClick={() => editField ? setEditField(null) : openFactEditor('age')}>Исправить факт</button>
        </div>
        {contactOpen && <form className="panel decision-form" onSubmit={e => {e.preventDefault(); void update('/contact', { expected_revision: detail.revision, contact: {location: location || null, callback_phone: phone || null} })}}><h3>Контакты вызова</h3><label>Учебный адрес<input value={location} onChange={e => setLocation(e.target.value)} /></label><label>Учебный номер<input value={phone} onChange={e => setPhone(e.target.value)} /></label><button className="button button-secondary" disabled={busy}>Сохранить контакт</button><button type="button" className="text-button" onClick={() => setContactOpen(false)}>Закрыть</button></form>}
        {editField && <div><FactEditor key={`${detail.call.id}:${editField.selection}:${editField.code}`} detail={detail} initialCode={editField.code} onSave={(code, body) => void update(`/facts/${code}`, body)} /><button className="text-button" type="button" onClick={() => setEditField(null)}>Закрыть исправление</button></div>}
      </>}
    </div>
    {shield && <StressPage index={0} onNext={() => {}} livePoints={points} />}
  </Shell>
}

function LiveSupervisor({ session, onLogout }: { session: LoginResponse; onLogout: () => void }) {
  const [dashboard, setDashboard] = useState<Dashboard | null>(null), [error, setError] = useState('')
  const [roster, setRoster] = useState<DemoRoster | null>(null)
  const token = session.access_token
  async function refresh() {
    try {
      const [next, demo] = await Promise.all([api<Dashboard>('/dashboard/summary', token), api<DemoRoster | null>('/dashboard/demo-roster', token)])
      setDashboard(next); setRoster(demo); setError('')
    } catch (e) { setError(String(e)) }
  }
  useEffect(() => { void refresh(); const timer = setInterval(() => void refresh(), 5000); return () => clearInterval(timer) }, [token])
  async function acknowledge(id: string) { try { await api(`/alerts/${id}/ack`, token, 'POST'); await refresh() } catch (e) { setError(String(e)) } }
  return <Shell user={session.user} onLogout={onLogout} connected>{error && <p role="alert">{error}</p>}{dashboard ? <SupervisorPage liveDashboard={dashboard} liveRoster={roster} onAcknowledge={id => void acknowledge(id)} /> : <p>Загрузка агрегатов…</p>}</Shell>
}

function Supervisor({ session, onLogout }: { session: LoginResponse; onLogout: () => void }) {
  if (import.meta.env.VITE_SUPERVISOR_LIVE === '1') return <LiveSupervisor session={session} onLogout={onLogout} />
  return <Shell user={session.user} onLogout={onLogout} connected>
    <p className="demo-label">Учебная витрина · синтетические данные, не измерения сотрудников</p>
    <SupervisorPage />
  </Shell>
}

export function App() {
  const [session, setSession] = useState<LoginResponse | null>(null)
  const navigate = useNavigate()
  const home = session ? session.user.role === 'dispatcher' ? '/dispatcher' : '/supervisor' : '/login'
  function logout() { setSession(null); navigate('/login', { replace: true }) }
  return <Routes>
    <Route path="/login" element={session ? <Navigate to={home} replace /> : <Login onLogin={value => {setSession(value); navigate(value.user.role === 'dispatcher' ? '/dispatcher' : '/supervisor', { replace: true })}} />} />
    <Route path="/dispatcher/*" element={session?.user.role === 'dispatcher' ? <Dispatcher session={session} onLogout={logout} /> : <Navigate to={home} replace />} />
    <Route path="/supervisor" element={session?.user.role === 'supervisor' ? <Supervisor session={session} onLogout={logout} /> : <Navigate to={home} replace />} />
    <Route path="*" element={<Navigate to={home} replace />} />
  </Routes>
}
