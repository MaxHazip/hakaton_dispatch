import { useState } from 'react'
import { PageHeader } from './Shell'
import { demoJobs, queuePriority } from './demoQueue'

const labels = { high: 'Высокий', normal: 'Обычный', low: 'Низкий' }

export function QueueDemo() {
  const [selected, setSelected] = useState<string>(demoJobs[0].id)
  const job = demoJobs.find(item => item.id === selected) ?? demoJobs[0]
  return <>
    <PageHeader title="Тест автоматического приоритета" description="Отдельная немедицинская симуляция очереди экспорта отчётов" />
    <section className="panel decision-form">
      <p>Фиксированные вымышленные задачи. Правило использует только время до дедлайна; к вызовам и медицинским решениям отношения не имеет.</p>
      <label>Задача<select value={selected} onChange={event => setSelected(event.target.value)}>{demoJobs.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
      <p>До дедлайна: {job.minutes} мин.</p>
      <p role="status">Автоматический приоритет учебной задачи: <strong>{labels[queuePriority(job.minutes)]}</strong></p>
      <p>Результат не сохраняется в БД и не передаётся в карточку вызова.</p>
    </section>
  </>
}
