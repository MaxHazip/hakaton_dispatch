import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import type { CallDetail, Shift, WSTranscriptPartial } from './types/contracts'
import { startLiveCapture } from './audio/live'
import type { LiveCapture } from './audio/live'
import { readPcmWav } from './audio/wav'
import { discoverAudioInputs, microphoneError } from './audio/devices'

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

export default function LiveDemo({ token, detail, setDetail, onPartial, onClearPartials }: {
  token: string; detail: CallDetail | null; setDetail: Dispatch<SetStateAction<CallDetail | null>>
  onPartial(partial: WSTranscriptPartial): void
  onClearPartials(callId: string): void
}) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([])
  const [callerDevice, setCallerDevice] = useState('')
  const [dispatcherDevice, setDispatcherDevice] = useState('')
  const [mode, setMode] = useState<'live' | 'caller_only' | 'wav' | 'manual'>('live')
  const [callerWav, setCallerWav] = useState<File | null>(null)
  const [dispatcherWav, setDispatcherWav] = useState<File | null>(null)
  const capture = useRef<{ callId: string; stream: LiveCapture } | null>(null)
  const latestDetail = useRef(detail)
  useLayoutEffect(() => { latestDetail.current = detail }, [detail])
  const mounted = useRef(false)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; capture.current?.stream.dispose(); capture.current = null }
  }, [])
  useEffect(() => {
    const running = capture.current
    if (running && (detail?.call.id !== running.callId || detail.call.status !== 'active'
        || detail.speech_status === 'complete' || detail.speech_status === 'failed')) {
      capture.current = null
      running.stream.dispose()
    }
  }, [detail?.call.id, detail?.call.status, detail?.speech_status])
  async function start() {
    setBusy(true); setMessage(''); capture.current?.stream.dispose(); capture.current = null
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
      if (!mounted.current) return
      setDetail(call)
      if (mode === 'manual') return
      const nextCapture = await startLiveCapture({ token, callId: call.call.id, ...(replay ? { replay } : mode === 'caller_only' ? { callerOnly: callerDevice } : { devices: { caller: callerDevice, dispatcher: dispatcherDevice } }),
        onSnapshot: next => setDetail(previous => previous?.call.id === next.call.id && next.revision >= previous.revision ? next : previous),
        onPartial: partial => { if (mounted.current) onPartial(partial) },
        onClearPartials,
        onError: setMessage })
      const latest = latestDetail.current
      if (mounted.current && !(latest?.call.id === call.call.id && latest.call.status !== 'active')) {
        capture.current = { callId: call.call.id, stream: nextCapture }
      } else nextCapture.dispose()
    } catch (e) { setMessage(microphoneError(e)) } finally { setBusy(false) }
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
    try {
      const inputs = await discoverAudioInputs(navigator.mediaDevices, window.isSecureContext)
      setDevices(inputs)
      setCallerDevice(inputs[0]?.deviceId ?? '')
      setDispatcherDevice(inputs[1]?.deviceId ?? '')
      if (!inputs.length) setMessage('Не найдено ни одного доступного микрофона')
      else if (inputs.length === 1) setMessage('Найден один микрофон. Выберите «Проверка одного микрофона» или подключите второй для полного демо.')
    } catch (e) { setDevices([]); setCallerDevice(''); setDispatcherDevice(''); setMessage(microphoneError(e)) } finally {
      setBusy(false)
    }
  }
  async function cancel() {
    if (!detail) return
    setBusy(true)
    try {
      const current = await request<CallDetail>(`/calls/${detail.call.id}`, token)
      const next = current.call.status === 'active'
        ? await request<CallDetail>(`/calls/${current.call.id}/cancel`, token,
          { expected_revision: current.revision, reason: 'Завершение учебной демонстрации' })
        : current
      setDetail(previous => previous?.call.id === next.call.id && next.revision >= previous.revision ? next : previous)
    } catch (e) { setMessage(String(e)) } finally { setBusy(false) }
  }
  const active = detail?.call.status === 'active'
  return <section className="panel">
    <h2>Учебная демонстрация микрофона</h2>
    <p>Только вымышленные сведения и добровольная реплика эксперта. Не для реальных вызовов.</p>
    <div>
      <label>Режим <select disabled={busy || active} value={mode} onChange={e => setMode(e.target.value as typeof mode)}>
        <option value="live">Два микрофона</option><option value="caller_only">Проверка одного микрофона (только заявитель)</option><option value="wav">Резерв: две WAV-дорожки</option><option value="manual">Ручной ввод</option>
      </select></label>
      {mode === 'live' || mode === 'caller_only' ? <div><button disabled={busy || active} onClick={() => void discoverMicrophones()}>Разрешить доступ и обнаружить микрофоны</button>
      <p>Доступно устройств: {devices.length}. {mode === 'caller_only' ? 'Тест ASR, канал диспетчера не записывается.' : 'Для полного демо нужны два разных устройства.'}</p>
      <label>Заявитель <select disabled={busy || active} value={callerDevice} onChange={e => setCallerDevice(e.target.value)}>
        <option value="">Выберите микрофон</option>
        {devices.map((device, index) => <option key={device.deviceId} value={device.deviceId}>{device.label || `Микрофон ${index + 1}`}</option>)}
      </select></label>
      {mode === 'live' && <label>Диспетчер <select disabled={busy || active} value={dispatcherDevice} onChange={e => setDispatcherDevice(e.target.value)}>
        <option value="">Выберите микрофон</option>
        {devices.map((device, index) => <option key={device.deviceId} value={device.deviceId}>{device.label || `Микрофон ${index + 1}`}</option>)}
      </select></label>}</div> : mode === 'wav' ? <div>
        <button type="button" disabled={busy || active} onClick={() => void sample()}>Загрузить учебную запись Ильи</button>
        <label>WAV заявителя <input disabled={busy || active} type="file" accept=".wav,audio/wav" onChange={e => setCallerWav(e.target.files?.[0] ?? null)} /></label>
        <label>WAV диспетчера <input disabled={busy || active} type="file" accept=".wav,audio/wav" onChange={e => setDispatcherWav(e.target.files?.[0] ?? null)} /></label>
        {callerWav && dispatcherWav && <p>{callerWav.name} · {dispatcherWav.name}</p>}
      </div> : null}
      <button className="button button-primary" disabled={busy || active || (mode === 'live' ? !callerDevice || !dispatcherDevice || callerDevice === dispatcherDevice : mode === 'caller_only' ? !callerDevice : mode === 'wav' ? !callerWav || !dispatcherWav : false)} onClick={() => void start()}>Начать учебный вызов</button>
      <button disabled={!active || busy || detail.speech_status !== 'open' || capture.current?.callId !== detail.call.id}
        onClick={() => capture.current?.stream.stop()}>Остановить аудио</button>
      <button disabled={busy || !active} onClick={() => void cancel()}>Отменить учебный вызов</button>
    </div>
    {message && <p role="alert">{message}</p>}
    {detail && <p aria-live="polite">Аудиопоток: {detail.speech_status}; версия: {detail.revision}</p>}
  </section>
}
