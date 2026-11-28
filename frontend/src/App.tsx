import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Activity, ArrowRight, Headphones, ShieldCheck } from 'lucide-react'
import { Navigate, Route, Routes, useNavigate } from 'react-router-dom'
import {
  archiveCall,
  demoSnapshot,
  demoTurns,
  demoUsers,
  initialArchive,
  mockConfirm,
  mockUnavailable,
  startingCall,
} from './demo'
import { Shell } from './Shell'
import { StressPage } from './Stress'
import { SupervisorPage } from './Supervisor'
import { firstStressIndex, stressTimeline } from './stressDemo'
import { Workspace } from './Workspace'
import type { Role, TriageEdit, User } from './types/contracts'

function Login({ onLogin }: { onLogin: (user: User) => void }) {
  const [login, setLogin] = useState<string>('dispatcher')
  const [password, setPassword] = useState('demo')
  const [error, setError] = useState('')

  function chooseRole(role: Role) {
    setLogin(role)
    setPassword('demo')
    setError('')
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const role = login.trim()
    if ((role !== 'dispatcher' && role !== 'supervisor') || password !== 'demo') {
      setError('Проверьте учебный логин и пароль.')
      return
    }
    onLogin(demoUsers[role])
  }

  return (
    <main className="login-shell">
      <section className="login-visual" aria-labelledby="login-brand">
        <div className="app-brand">
          <span>
            <Activity size={24} />
          </span>
          <div>
            <strong>Диспетчерская</strong>
            <small>Служба скорой помощи</small>
          </div>
        </div>
        <div className="login-intro">
          <h1 id="login-brand">Рабочее место диспетчера</h1>
          <p>Вызовы, поддержка разговора и состояние смены.</p>
        </div>
      </section>
      <section className="login-form-wrap panel" aria-labelledby="login-title">
        <form className="login-form" onSubmit={submit}>
          <div>
            <h2 id="login-title">Вход в диспетчерскую</h2>
            <p>Выберите роль для учебного просмотра.</p>
          </div>
          <div className="role-options" aria-label="Учебная роль">
            <button
              type="button"
              aria-pressed={login === 'dispatcher'}
              onClick={() => chooseRole('dispatcher')}
            >
              <Headphones size={19} /> Диспетчер
            </button>
            <button
              type="button"
              aria-pressed={login === 'supervisor'}
              onClick={() => chooseRole('supervisor')}
            >
              <ShieldCheck size={19} /> Супервайзер
            </button>
          </div>
          <label>
            Логин
            <input
              autoComplete="username"
              required
              value={login}
              onChange={(event) => {
                setLogin(event.target.value)
                setError('')
              }}
            />
          </label>
          <label>
            Пароль
            <input
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => {
                setPassword(event.target.value)
                setError('')
              }}
            />
          </label>
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <button className="button button-primary" type="submit">
            Войти в демо <ArrowRight size={17} />
          </button>
        </form>
      </section>
    </main>
  )
}

function DispatcherSession({ user, onLogout }: { user: User; onLogout: () => void }) {
  const [snapshot, setSnapshot] = useState(startingCall)
  const [history, setHistory] = useState([initialArchive])
  const [stressIndex, setStressIndex] = useState(firstStressIndex)
  const [playing, setPlaying] = useState(false)
  const [resetVersion, setResetVersion] = useState(0)
  const turnIndex = snapshot.questions.filter((item) => item.status === 'answered').length
  const hasNext = snapshot.call.status === 'active' && turnIndex < demoTurns.length
  const reviewed = snapshot.decision?.reviewed_analysis_revision === snapshot.analysis_revision

  function nextStress() {
    setStressIndex((index) => Math.min(index + 1, stressTimeline.length - 1))
  }

  function nextTurn() {
    if (!hasNext) return
    setSnapshot((current) => demoSnapshot(current, turnIndex))
    nextStress()
  }

  useEffect(() => {
    if (!playing || !hasNext) return
    const timer = window.setTimeout(() => {
      setSnapshot((current) => demoSnapshot(current, turnIndex))
      setStressIndex((index) => Math.min(index + 1, stressTimeline.length - 1))
      if (turnIndex + 1 === demoTurns.length) setPlaying(false)
    }, 1500)
    return () => window.clearTimeout(timer)
  }, [playing, hasNext, turnIndex])

  function confirm(edit: TriageEdit) {
    setSnapshot((current) => mockConfirm(current, edit, user))
  }

  function finish() {
    if (!reviewed) return
    const record = archiveCall(snapshot)
    if (!record) return
    setSnapshot(record.snapshot)
    setHistory((items) => [
      record,
      ...items.filter((item) => item.card.call_id !== record.card.call_id),
    ])
    setPlaying(false)
  }

  function reset() {
    if (snapshot.call.status === 'active') {
      setSnapshot({ ...startingCall, call: { ...snapshot.call, confirmed_priority: null } })
    } else {
      setSnapshot({ ...startingCall, call: { ...startingCall.call, id: crypto.randomUUID() } })
    }
    setPlaying(false)
    setResetVersion((version) => version + 1)
  }

  return (
    <Shell user={user} stress={stressTimeline[stressIndex]} onLogout={onLogout}>
      <Routes>
        <Route
          index
          element={
            <Workspace
              key={resetVersion}
              snapshot={snapshot}
              history={history}
              reviewed={reviewed}
              playing={playing && hasNext}
              onTogglePlaying={() => setPlaying((value) => !value)}
              onNextTurn={nextTurn}
              onConfirm={confirm}
              onFinish={finish}
              onReset={reset}
              onFailAnalysis={() => {
                setPlaying(false)
                setSnapshot(mockUnavailable)
              }}
            />
          }
        />
        <Route path="shield" element={<StressPage index={stressIndex} onNext={nextStress} />} />
        <Route path="*" element={<Navigate to="/dispatcher" replace />} />
      </Routes>
    </Shell>
  )
}

function homeFor(user: User | null) {
  if (!user) return '/login'
  return user.role === 'supervisor' ? '/supervisor' : '/dispatcher'
}

export function MockApp() {
  const [user, setUser] = useState<User | null>(null)
  const navigate = useNavigate()
  const home = homeFor(user)

  function signIn(nextUser: User) {
    setUser(nextUser)
    navigate(homeFor(nextUser), { replace: true })
  }

  function signOut() {
    setUser(null)
    navigate('/login', { replace: true })
  }

  return (
    <Routes>
      <Route
        path="/login"
        element={user ? <Navigate to={home} replace /> : <Login onLogin={signIn} />}
      />
      <Route
        path="/dispatcher/*"
        element={
          user?.role === 'dispatcher' ? (
            <DispatcherSession user={user} onLogout={signOut} />
          ) : (
            <Navigate to={home} replace />
          )
        }
      />
      <Route
        path="/supervisor"
        element={
          user?.role === 'supervisor' ? (
            <Shell user={user} onLogout={signOut}>
              <SupervisorPage />
            </Shell>
          ) : (
            <Navigate to={home} replace />
          )
        }
      />
      <Route path="*" element={<Navigate to={home} replace />} />
    </Routes>
  )
}
