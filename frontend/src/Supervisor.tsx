import { useState } from 'react'
import { Bell, Building2, Check, Monitor, PhoneCall, Users, Waves } from 'lucide-react'
import { PageHeader, PanelHeading, ZoneBadge, zoneNames } from './Shell'
import { ShiftChart } from './ShiftChart'
import { demoDepartments, demoDepartmentTrend, demoRoster } from './stressDemo'
import type { DepartmentSummary, Zone } from './types/contracts'

const zoneKeys = {
  green: 'green_count',
  yellow: 'yellow_count',
  red: 'red_count',
  unknown: 'unknown_count',
} as const satisfies Record<Zone, keyof DepartmentSummary>
const zones = Object.keys(zoneKeys) as Zone[]
const timeFormat = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit' })

export function SupervisorPage() {
  const [department, setDepartment] = useState('all')
  const [acknowledged, setAcknowledged] = useState<string[]>([])
  const selected = demoDepartments.filter(
    ({ dashboard }) => department === 'all' || dashboard.summary.department_id === department,
  )
  const dispatchers = demoRoster.filter(
    ({ departmentId }) => department === 'all' || departmentId === department,
  )
  const summaries = selected.map(({ dashboard }) => dashboard.summary)
  const visible = summaries.filter((item) => !item.suppressed)
  const total = summaries.reduce((sum, item) => sum + item.active_dispatchers, 0)
  const covered = visible.reduce((sum, item) => sum + item.active_dispatchers, 0)
  const calls = summaries.reduce((sum, item) => sum + item.calls_this_shift_total, 0)
  const counts = (zone: Zone) => visible.reduce((sum, item) => sum + (item[zoneKeys[zone]] ?? 0), 0)
  const alerts = selected.flatMap(({ name, dashboard }) =>
    dashboard.alerts.map((alert) => ({ name, alert })),
  )
  const unread = alerts.filter(
    ({ alert }) => alert.status === 'new' && !acknowledged.includes(alert.id),
  ).length

  return (
    <>
      <PageHeader
        title="Нагрузка подразделений"
        description="Сводка по сменам и групповые оповещения."
      >
        <label className="department-picker">
          Подразделение
          <select value={department} onChange={(event) => setDepartment(event.target.value)}>
            <option value="all">Все подразделения</option>
            {demoDepartments.map(({ name, dashboard }) => (
              <option key={name} value={dashboard.summary.department_id}>
                {name}
              </option>
            ))}
          </select>
        </label>
      </PageHeader>
      <div className="supervisor-metrics">
        <div className="panel metric">
          <Users size={21} />
          <span>На смене</span>
          <strong>{total}</strong>
        </div>
        <div className="panel metric">
          <PhoneCall size={21} />
          <span>Вызовы за смену</span>
          <strong>{calls}</strong>
        </div>
        <div className="panel metric">
          <Bell size={21} />
          <span>Новые оповещения</span>
          <strong>{unread}</strong>
        </div>
      </div>
      <ShiftChart
        key={department}
        points={demoDepartmentTrend(selected.map(({ dashboard }) => dashboard))}
        caption={
          department === 'all'
            ? 'Учебный индекс · Среднее по подразделениям'
            : 'Учебный индекс · Среднее по выбранному подразделению'
        }
        showPeaks
      />
      <div className="supervisor-grid">
        <section className="panel">
          <PanelHeading
            icon={<Waves size={21} />}
            title="Распределение по зонам"
            caption={`Сводка по ${covered} из ${total} сотрудников на смене`}
          />
          {covered > 0 ? (
            <>
              <div
                className="zone-bar"
                role="img"
                aria-label={zones.map((zone) => `${zone}: ${counts(zone)}`).join(', ')}
              >
                {zones
                  .filter((zone) => counts(zone) > 0)
                  .map((zone) => (
                    <span
                      key={zone}
                      className={`zone-${zone}`}
                      style={{ flexGrow: counts(zone) }}
                    />
                  ))}
              </div>
              <ul className="zone-legend">
                {zones.map((zone) => (
                  <li key={zone}>
                    <ZoneBadge zone={zone} />
                    <strong>{counts(zone)}</strong>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="empty-message">Недостаточно данных для отображения зон.</p>
          )}
        </section>
        <section className="panel">
          <PanelHeading
            icon={<Bell size={21} />}
            title="Групповые оповещения"
            caption="Устойчивый рост нагрузки"
          />
          {alerts.length ? (
            alerts.map(({ alert, name }) => {
              const seen = alert.status === 'acknowledged' || acknowledged.includes(alert.id)
              return (
                <article className="alert-card zone-red" key={alert.id}>
                  <div>
                    <strong>{name}</strong>
                    <time>{timeFormat.format(new Date(alert.created_at))}</time>
                  </div>
                  <p>{alert.message}</p>
                  {seen ? (
                    <span className="alert-seen">
                      <Check size={15} /> Просмотрено
                    </span>
                  ) : (
                    <button
                      className="button button-secondary"
                      type="button"
                      onClick={() => setAcknowledged((current) => [...current, alert.id])}
                    >
                      Подтвердить просмотр
                    </button>
                  )}
                </article>
              )
            })
          ) : (
            <p className="empty-message">Оповещений пока нет.</p>
          )}
        </section>
      </div>
      <section className="panel team-panel">
        <PanelHeading icon={<Building2 size={21} />} title="Сводка по подразделениям" />
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Подразделение</th>
                <th>На смене</th>
                <th>Зелёная</th>
                <th>Жёлтая</th>
                <th>Красная</th>
                <th>Без оценки</th>
                <th>Средний индекс</th>
              </tr>
            </thead>
            <tbody>
              {selected.map(({ name, dashboard: { summary } }) => (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  <td>{summary.active_dispatchers}</td>
                  {summary.suppressed ? (
                    <td colSpan={5}>Недостаточно данных для отображения зон</td>
                  ) : (
                    <>
                      {zones.map((zone) => (
                        <td key={zone}>{summary[zoneKeys[zone]] ?? '—'}</td>
                      ))}
                      <td>{summary.mean_score ?? '—'}</td>
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="panel">
        <PanelHeading
          icon={<Users size={21} />}
          title="Диспетчеры на смене"
          caption="Учебные профили и синтетические показатели"
        />
        <ul className="dispatcher-grid" aria-label="Учебный список диспетчеров на смене">
          {dispatchers.map(({ departmentName, name, seat, score, zone }) => (
            <li key={seat} className={`dispatcher-card zone-${zone}`}>
              <div className="dispatcher-seat">
                <Monitor size={15} aria-hidden="true" />
                <div>
                  <span>Место</span> <strong>{seat}</strong>
                </div>
              </div>
              <div className="dispatcher-content">
                <div className="dispatcher-identity">
                  <h3>{name}</h3>
                  <p>{departmentName}</p>
                </div>
                <div className="dispatcher-card-reading">
                  <div className="dispatcher-score">
                    <span>Индекс нагрузки</span>
                    <div>
                      <strong>{score ?? '—'}</strong>
                      {score !== null && <span> / 100</span>}
                    </div>
                  </div>
                  <span className="dispatcher-state">
                    {zone === 'unknown' ? 'Нет оценки' : zoneNames[zone]}
                  </span>
                </div>
                <div className="dispatcher-score-track" aria-hidden="true">
                  {score !== null && <span style={{ width: `${score}%` }} />}
                </div>
              </div>
            </li>
          ))}
        </ul>
      </section>
    </>
  )
}
