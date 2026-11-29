import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Activity, ArrowRight } from 'lucide-react'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { Shell } from './Shell'
import { StressPage } from './Stress'
import { Workspace } from './Workspace'
import { SupervisorPage } from './Supervisor'
import type { DemoRoster } from './demoRoster'
import { CallerPage } from './calls/CallerPage'
import { DispatcherCall } from './calls/DispatcherCall'
import type { ArchivedCall } from './demo'
import type { CallCard, CallDetail, CallPage, CallSummary, Dashboard, LoginResponse, PersonalStress, StressHistory, TriageEdit } from './types/contracts'

import { clearPartialsForCall, retainCallPartials, updatePartial } from './audio/partials'
import type { PartialTranscripts } from './audio/partials'
import type { WSTranscriptPartial } from './types/contracts'
async function api<T>(path: string, token = '', method = 'GET', body?: unknown): Promise<T> {
  let response: Response
  try { response = await fetch(`/api/v1${path}`, { method, cache: 'no-store', headers: {
    ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
  }, ...(body !== undefined ? { body: JSON.stringify(body) } : {}) })
  } catch { throw Error(`Нет связи с сервером: ${method} /api/v1${path}. Проверьте запуск Backend и Vite.`) }
  const data = await response.json().catch(() => { throw Error(`Некорректный ответ сервера: ${method} /api/v1${path} (HTTP ${response.status})`) })
  if (!response.ok) throw Error(`${data.error?.message ?? `HTTP ${response.status}`} (${method} ${path})`)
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

function Dispatcher({ session, onLogout }: { session: LoginResponse; onLogout: () => void }) {
  const token = session.access_token
  const [detail, setDetail] = useState<CallDetail | null>(null), [history, setHistory] = useState<ArchivedCall[]>([])
  const [view, setView] = useState<'call' | 'history'>('call')
  const [cancelled, setCancelled] = useState<CallSummary[]>([])
  const [historyLoading, setHistoryLoading] = useState(false), [historyError, setHistoryError] = useState('')
  const historyRequest = useRef(0)
  const [stress, setStress] = useState<PersonalStress | null>(null), [points, setPoints] = useState<StressHistory['points']>([])
  const [error, setError] = useState(''), [busy, setBusy] = useState(false)
  const [override, setOverride] = useState('')
  const [partials, setPartials] = useState<PartialTranscripts>({})
  const openCall = useRef<string | undefined>(undefined)
  useLayoutEffect(() => {
    openCall.current = detail?.call.status === 'active' && detail.speech_status === 'open' ? detail.call.id : undefined
  }, [detail])
  const onPartial = useCallback((partial: WSTranscriptPartial) => {
    if (openCall.current === partial.call_id) setPartials(previous => updatePartial(previous, partial))
  }, [])
  const onClearPartials = useCallback((callId: string) => {
    setPartials(previous => clearPartialsForCall(previous, callId))
  }, [])
  useEffect(() => {
    setPartials(previous => retainCallPartials(previous, detail))
  }, [detail])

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
          if (active) setDetail(old => old ?? snapshot)
        }
      } catch (e) { if (active) setError(String(e)) }
    }
    void load(); return () => { active = false }
  }, [token])
  const callId = detail?.call.id
  const callStatus = detail?.call.status
  useEffect(() => { void loadHistory(); return () => { historyRequest.current++ } }, [token, view, callStatus])
  useEffect(() => { setOverride('') }, [callId])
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
  async function update(path: string, body: unknown) {
    if (!detail || busy) return false
    setBusy(true); setError('')
    try {
      const next = await api<CallDetail>(`/calls/${detail.call.id}${path}`, token, 'PATCH', body)
      setDetail(old => old?.call.id === next.call.id && next.revision >= old.revision ? next : old)
      return true
    } catch (e) { setError(String(e)); return false } finally { setBusy(false) }
  }
  async function cancelCall() {
    if (!detail || busy || !window.confirm('Отменить вызов без сохранения карточки? После отмены поля доступны только для просмотра.')) return
    setBusy(true); setError('')
    try {
      const next = await api<CallDetail>(`/calls/${detail.call.id}/cancel`, token, 'POST', {
        expected_revision: detail.revision, reason: 'Отменено диспетчером',
      })
      setDetail(old => old?.call.id === next.call.id && next.revision >= old.revision ? next : old)
    } catch (e) { setError(String(e)) } finally { setBusy(false) }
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
  return <Shell user={session.user} stress={stress?.current ?? undefined} connected onLogout={onLogout}>
    {error && <p className="panel form-error" role="alert">{error}</p>}
    <div hidden={shield}>
      <div hidden={view === 'history'}>
        <DispatcherCall token={token} detail={detail} setDetail={setDetail} onPartial={onPartial} onClearPartials={onClearPartials} />
        {detail?.call.status === 'active' && <button className="button button-secondary" disabled={busy} onClick={() => void cancelCall()}>Отменить вызов без карточки</button>}
      </div>
      <Workspace snapshot={detail} partials={partials} history={history} cancelled={cancelled} historyLoading={historyLoading} historyError={historyError} onRefreshHistory={() => void loadHistory()} controlledView={view} onViewChange={setView} reviewed={reviewed} playing={false} connected onTogglePlaying={() => {}} onNextTurn={() => {}} onReset={() => {}} onFailAnalysis={() => {}} onConfirm={(edit: TriageEdit) => void update('/triage', edit)} onFinish={() => void finish()} onRetryAnalysis={() => void retryAnalysis()} retryBusy={busy} onSaveFact={async (code, body) => await update(`/facts/${code}`, body)} manualOverride={override} onManualOverrideChange={setOverride} />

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
    <SupervisorPage />
  </Shell>
}

export function App() {
  const [session, setSession] = useState<LoginResponse | null>(null)
  const navigate = useNavigate()
  const home = session ? session.user.role === 'dispatcher' ? '/dispatcher' : '/supervisor' : '/login'
  function logout() { setSession(null); navigate('/login', { replace: true }) }
  return <Routes>
    <Route path="/caller" element={<CallerPage />} />
    <Route path="/login" element={session ? <Navigate to={home} replace /> : <Login onLogin={value => {setSession(value); navigate(value.user.role === 'dispatcher' ? '/dispatcher' : '/supervisor', { replace: true })}} />} />
    <Route path="/dispatcher/*" element={session?.user.role === 'dispatcher' ? <Dispatcher session={session} onLogout={logout} /> : <Navigate to={home} replace />} />
    <Route path="/supervisor" element={session?.user.role === 'supervisor' ? <Supervisor session={session} onLogout={logout} /> : <Navigate to={home} replace />} />
    <Route path="*" element={<Navigate to={home} replace />} />
  </Routes>
}
