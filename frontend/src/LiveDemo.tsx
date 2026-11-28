import { useEffect, useRef, useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import type { CallDetail, Shift } from './types/contracts'
import { startLiveCapture } from './audio/live'
import type { LiveCapture } from './audio/live'
import { readPcmWav } from './audio/wav'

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

export default function LiveDemo({ token, detail, setDetail }: { token: string; detail: CallDetail | null; setDetail: Dispatch<SetStateAction<CallDetail | null>> }) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([])
  const [callerDevice, setCallerDevice] = useState('')
  const [dispatcherDevice, setDispatcherDevice] = useState('')
  const [mode, setMode] = useState<'live' | 'wav' | 'manual'>('live')
  const [callerWav, setCallerWav] = useState<File | null>(null)
  const [dispatcherWav, setDispatcherWav] = useState<File | null>(null)
  const capture = useRef<LiveCapture | null>(null)
  useEffect(() => () => capture.current?.dispose(), [])
  async function start() {
    setBusy(true); setMessage(''); capture.current?.dispose()
    try {
      let replay: { caller: ArrayBuffer; dispatcher: ArrayBuffer } | undefined
      if (mode === 'wav') {
        if (!callerWav || !dispatcherWav) throw new Error('Выберите обе WAV-дорожки')
        if ([callerWav, dispatcherWav].some(file => file.size > 24_000_000)) throw new Error('WAV превышает лимит')
        replay = { caller: readPcmWav(await callerWav.arrayBuffer()), dispatcher: readPcmWav(await dispatcherWav.arrayBuffer()) }
        if (replay.caller.byteLength !== replay.dispatcher.byteLength) throw new Error('Дорожки должны иметь одинаковую длительность')
      }
      const shift = await request<Shift | null>('/shifts/current', token)
      if (!shift) {
        const response = await fetch('/api/v1/shifts/start', { method: 'POST', headers: { Authorization: `Bearer ${token}` } })
        if (!response.ok) throw new Error('Не удалось открыть смену')
      }
      const call = await request<CallDetail>('/calls', token, { source: mode === 'manual' ? 'manual' : mode === 'wav' ? 'demo_replay' : 'dual_channel' })
      setDetail(call)
      if (mode === 'manual') return
      capture.current = await startLiveCapture({ token, callId: call.call.id, ...(replay ? { replay } : { devices: { caller: callerDevice, dispatcher: dispatcherDevice } }),
        onSnapshot: next => setDetail(previous => previous?.call.id === next.call.id && next.revision >= previous.revision ? next : previous),
        onError: setMessage })
    } catch (e) { setMessage(String(e)) } finally { setBusy(false) }
  }
  async function sample() {
    setBusy(true); setMessage('')
    try {
      const tracks = await Promise.all([
        fetch(new URL('../../demo/audio/first-call-caller.wav', import.meta.url)),
        fetch(new URL('../../demo/audio/first-call-dispatcher.wav', import.meta.url)),
      ])
      if (tracks.some(track => !track.ok)) throw Error('Не удалось загрузить учебные дорожки')
      setCallerWav(new File([await tracks[0].arrayBuffer()], 'first-call-caller.wav'))
      setDispatcherWav(new File([await tracks[1].arrayBuffer()], 'first-call-dispatcher.wav'))
    } catch (e) { setMessage(String(e)) } finally { setBusy(false) }
  }
  async function discoverMicrophones() {
    setBusy(true); setMessage('')
    let permission: MediaStream | undefined
    try {
      permission = await navigator.mediaDevices.getUserMedia({ audio: true })
      const inputs = (await navigator.mediaDevices.enumerateDevices()).filter(device => device.kind === 'audioinput' && device.deviceId && !['default', 'communications'].includes(device.deviceId))
      setDevices(inputs)
      setCallerDevice(inputs[0]?.deviceId ?? '')
      setDispatcherDevice(inputs[1]?.deviceId ?? '')
      if (inputs.length < 2) setMessage('Подключите два физических микрофона и обновите список')
    } catch (e) { setMessage(String(e)) } finally {
      permission?.getTracks().forEach(track => track.stop())
      setBusy(false)
    }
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
  return <section className="panel">
    <h2>Учебная демонстрация микрофона</h2>
    <p>Только вымышленные сведения и добровольная реплика эксперта. Не для реальных вызовов.</p>
    <div>
      <label>Режим <select disabled={busy || active} value={mode} onChange={e => setMode(e.target.value as typeof mode)}>
        <option value="live">Два микрофона</option><option value="wav">Резерв: две WAV-дорожки</option><option value="manual">Ручной ввод</option>
      </select></label>
      {mode === 'live' ? <div><button disabled={busy || active} onClick={() => void discoverMicrophones()}>Обновить список микрофонов</button>
      <label>Заявитель <select disabled={busy || active} value={callerDevice} onChange={e => setCallerDevice(e.target.value)}>
        <option value="">Выберите микрофон</option>
        {devices.map((device, index) => <option key={device.deviceId} value={device.deviceId}>{device.label || `Микрофон ${index + 1}`}</option>)}
      </select></label>
      <label>Диспетчер <select disabled={busy || active} value={dispatcherDevice} onChange={e => setDispatcherDevice(e.target.value)}>
        <option value="">Выберите микрофон</option>
        {devices.map((device, index) => <option key={device.deviceId} value={device.deviceId}>{device.label || `Микрофон ${index + 1}`}</option>)}
      </select></label></div> : mode === 'wav' ? <div>
        <button type="button" disabled={busy || active} onClick={() => void sample()}>Загрузить учебную запись Ильи</button>
        <label>WAV заявителя <input disabled={busy || active} type="file" accept=".wav,audio/wav" onChange={e => setCallerWav(e.target.files?.[0] ?? null)} /></label>
        <label>WAV диспетчера <input disabled={busy || active} type="file" accept=".wav,audio/wav" onChange={e => setDispatcherWav(e.target.files?.[0] ?? null)} /></label>
        {callerWav && dispatcherWav && <p>{callerWav.name} · {dispatcherWav.name}</p>}
      </div> : null}
      <button className="button button-primary" disabled={busy || active || (mode === 'live' ? !callerDevice || !dispatcherDevice || callerDevice === dispatcherDevice : mode === 'wav' ? !callerWav || !dispatcherWav : false)} onClick={() => void start()}>Начать учебный вызов</button>
      <button disabled={!active || busy || detail.speech_status !== 'open'} onClick={() => capture.current?.stop()}>Остановить аудио</button>
      <button disabled={busy || !active} onClick={() => void cancel()}>Отменить учебный вызов</button>
    </div>
    {message && <p role="alert">{message}</p>}
    {detail && <p aria-live="polite">Аудиопоток: {detail.speech_status}; версия: {detail.revision}</p>}
  </section>
}
