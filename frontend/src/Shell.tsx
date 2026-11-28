import type { ReactNode } from 'react'
import { Activity, Building2, Headphones, HeartPulse, LogOut, PhoneCall, ShieldCheck } from 'lucide-react'
import { Link, NavLink } from 'react-router-dom'
import type { StressPoint, User, Zone } from './types/contracts'

export const zoneNames: Record<Zone, string> = {
  green: 'Зелёная зона',
  yellow: 'Жёлтая зона',
  red: 'Красная зона',
  unknown: 'Недостаточно данных',
}

export function ZoneBadge({ zone, label }: { zone: Zone; label?: string }) {
  return <span className={`zone-badge zone-${zone}`}><i />{label ?? zoneNames[zone]}</span>
}

export function PageHeader({ title, description, children }: { title: string; description: string; children?: ReactNode }) {
  return (
    <header className="page-heading">
      <div><h1>{title}</h1><p>{description}</p></div>
      {children}
    </header>
  )
}

export function PanelHeading({ icon, title, caption }: { icon: ReactNode; title: string; caption?: string }) {
  return (
    <header className="panel-heading">
      <span className="icon-tile" aria-hidden="true">{icon}</span>
      <div><h2>{title}</h2>{caption && <p>{caption}</p>}</div>
    </header>
  )
}

export function Shell({ user, stress, onLogout, children, connected = false }: {
  user: User
  stress?: StressPoint
  onLogout: () => void
  children: ReactNode
  connected?: boolean
}) {
  const isSupervisor = user.role === 'supervisor'
  return (
    <div className="app-layout">
      <aside className="app-sidebar">
        <div className="app-brand">
          <span><Activity size={23} /></span>
          <div><strong>Диспетчерская</strong><small>Служба скорой помощи</small></div>
        </div>
        <nav aria-label="Разделы приложения">
          {isSupervisor ? (
            <NavLink to="/supervisor"><Building2 size={19} /><span>Подразделения</span></NavLink>
          ) : (
            <>
              <NavLink to="/dispatcher" end><PhoneCall size={19} /><span>Рабочее место</span></NavLink>
              <NavLink to="/dispatcher/shield"><HeartPulse size={19} /><span>Эмоциональный щит</span></NavLink>
            </>
          )}
        </nav>
        <div className="sidebar-bottom">
          <div className="profile">
            <span className="profile-avatar">{isSupervisor ? <ShieldCheck size={19} /> : <Headphones size={19} />}</span>
            <div><strong>{user.display_name}</strong><small>{isSupervisor ? 'Супервайзер' : 'Диспетчер'}</small></div>
          </div>
          <button type="button" className="logout-button" onClick={onLogout}><LogOut size={17} /><span>Выйти</span></button>
        </div>
      </aside>
      <main className="app-main">
        <div className="top-bar">
          <span className="demo-label"><i /> {connected ? 'Учебная система · API' : 'Мок-режим'}</span>
          {stress && (
            <Link className="self-widget" to="/dispatcher/shield" aria-label={`Личный индикатор: ${zoneNames[stress.result.zone]}`}>
              <HeartPulse size={17} />
              <span>Моя нагрузка</span>
              <span aria-live="polite"><ZoneBadge zone={stress.result.zone} /></span>
              {stress.result.score !== null && <b>{stress.result.score}</b>}
            </Link>
          )}
        </div>
        {children}
      </main>
    </div>
  )
}
