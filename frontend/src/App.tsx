import { useEffect, useState } from 'react'
import LiveDemo from './LiveDemo'

type ServiceStatus = 'checking' | 'ok' | 'unavailable'

const labels: Record<ServiceStatus, string> = {
  checking: 'Проверка…',
  ok: 'Доступен',
  unavailable: 'Недоступен',
}

async function checkService(path: string, signal: AbortSignal): Promise<ServiceStatus> {
  try {
    const response = await fetch(path, { signal })
    if (!response.ok) return 'unavailable'
    const body: unknown = await response.json()
    return typeof body === 'object' && body !== null && 'status' in body && body.status === 'ok'
      ? 'ok'
      : 'unavailable'
  } catch {
    return 'unavailable'
  }
}

export default function App() {
  const [backend, setBackend] = useState<ServiceStatus>('checking')
  const [database, setDatabase] = useState<ServiceStatus>('checking')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(5000)])
    void Promise.all([
      checkService('/health', signal),
      checkService('/health/db', signal),
    ]).then(([api, db]) => {
      if (!controller.signal.aborted) {
        setBackend(api)
        setDatabase(db)
      }
    })
    return () => controller.abort()
  }, [attempt])

  function refresh() {
    setBackend('checking')
    setDatabase('checking')
    setAttempt((value) => value + 1)
  }

  return (
    <main>
      <h1>Hakaton Dispatch</h1>
      <p>Техническая проверка окружения. Рабочий интерфейс будет реализован frontend-командой.</p>
      <dl aria-live="polite">
        <div><dt>React + TypeScript</dt><dd>Доступен</dd></div>
        <div><dt>FastAPI</dt><dd data-status={backend}>{labels[backend]}</dd></div>
        <div><dt>PostgreSQL</dt><dd data-status={database}>{labels[database]}</dd></div>
      </dl>
      <button onClick={refresh}>Проверить снова</button>
      <LiveDemo />
    </main>
  )
}
