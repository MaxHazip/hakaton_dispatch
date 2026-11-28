import { useEffect, useRef, useState } from 'react'
import type { CallDetail, LoginResponse, Shift } from './types/contracts'
import { startLiveCapture } from './audio/live'
import type { LiveCapture } from './audio/live'

async function request<T>(path: string, token?: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await response.json()
  if (!response.ok) throw new Error(data.error?.message ?? 'Ошибка запроса')
  return data as T
}

export default function LiveDemo() {
  const [login, setLogin] = useState('dispatcher1')
  const [password, setPassword] = useState('')
  const [token, setToken] = useState('')
  const [detail, setDetail] = useState<CallDetail | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const capture = useRef<LiveCapture | null>(null)
  useEffect(() => () => capture.current?.dispose(), [])
  async function authenticate() {
    setBusy(true); setMessage('')
    try {
      const data = await request<LoginResponse>('/auth/login', undefined, { login, password })
      if (data.user.role !== 'dispatcher') throw new Error('Нужна учётная запись диспетчера')
      setToken(data.access_token); setPassword('')
    } catch (e) { setMessage(String(e)); setPassword('') } finally { setBusy(false) }
  }
  async function start() {
    setBusy(true); setMessage(''); capture.current?.dispose()
    try {
      const shift = await request<Shift | null>('/shifts/current', token)
      if (!shift) {
        const response = await fetch('/api/v1/shifts/start', { method: 'POST', headers: { Authorization: `Bearer ${token}` } })
        if (!response.ok) throw new Error('Не удалось открыть смену')
      }
      const call = await request<CallDetail>('/calls', token, { source: 'dual_channel' })
      setDetail(call)
      capture.current = await startLiveCapture({ token, callId: call.call.id, speaker: 'caller',
        onSnapshot: next => setDetail(previous => !previous || next.revision >= previous.revision ? next : previous),
        onError: setMessage })
    } catch (e) { setMessage(String(e)) } finally { setBusy(false) }
  }
  async function cancel() {
    if (!detail) return
    setBusy(true); capture.current?.dispose()
    try {
      const current = await request<CallDetail>(`/calls/${detail.call.id}`, token)
      if (current.call.status === 'active') {
        setDetail(await request<CallDetail>(`/calls/${current.call.id}/cancel`, token,
          { expected_revision: current.revision, reason: 'Завершение учебной демонстрации' }))
      } else setDetail(current)
    } catch (e) { setMessage(String(e)) } finally { setBusy(false) }
  }
  const active = detail?.call.status === 'active'
  return <section>
    <h2>Учебная демонстрация микрофона</h2>
    <p>Только вымышленные сведения и добровольная реплика эксперта. Не для реальных вызовов.</p>
    {!token ? <div>
      <input aria-label="Логин" value={login} onChange={e => setLogin(e.target.value)} />
      <input aria-label="Пароль" type="password" value={password} onChange={e => setPassword(e.target.value)} />
      <button disabled={busy || !password} onClick={() => void authenticate()}>Войти</button>
    </div> : <div>
      <button disabled={busy || active} onClick={() => void start()}>Начать учебный вызов</button>
      <button disabled={!active || busy || detail.speech_status !== 'open'} onClick={() => capture.current?.stop()}>Остановить микрофон</button>
      <button disabled={busy || !active} onClick={() => void cancel()}>Отменить учебный вызов</button>
    </div>}
    {message && <p role="alert">{message}</p>}
    {detail && <div aria-live="polite">
      <p>Аудиопоток: {detail.speech_status}; версия: {detail.revision}</p>
      <h3>Финальная расшифровка</h3>
      <ul>{detail.transcript.map(segment => <li key={segment.id}>{segment.text}</li>)}</ul>
      <h3>Извлечённые данные (проверьте вручную)</h3>
      <ul>{detail.facts.map(fact => <li key={fact.code}>{fact.code}: {fact.status === 'known' ? String(fact.value) : 'не подтверждено'}</li>)}</ul>
      {detail.suggestion.reasons.length > 0 && <ul>{detail.suggestion.reasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul>}
      <p>Следующий шаг: проверить расшифровку и заполнить карточку. Автоматическая медицинская категория не рассчитывается.</p>
    </div>}
  </section>
}
