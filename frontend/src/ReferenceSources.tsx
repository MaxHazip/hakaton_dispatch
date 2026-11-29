import { useState } from 'react'
import { BookOpen } from 'lucide-react'
import { PanelHeading } from './Shell'
import { searchReferenceSources } from './referenceSources'

export function ReferenceSources() {
  const [query, setQuery] = useState('')
  const sources = searchReferenceSources(query)
  return <section className="panel script-panel call-reference-panel">
    <PanelHeading icon={<BookOpen size={21} />} title="Реестр справочных источников" caption="Ручной поиск по названию, году или имени файла" />
    <p className="analysis-reason">Документы предоставлены командой. Здесь представлены только библиографические данные; поиск не анализирует вызов и не формирует медицинских рекомендаций.</p>
    <p className="analysis-reason"><a href="https://cr.minzdrav.gov.ru/clin-rec" target="_blank" rel="noopener noreferrer">Открыть каталог клинических рекомендаций</a></p>
    <label>Поиск документа<input type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Название или номер документа" /></label>
    <p className="analysis-reason" role="status">Найдено: {sources.length}</p>
    <ul className="reference-source-list">
      {sources.map(source => <li key={source.id}>
        <strong>{source.title}</strong>
        <p className="analysis-reason">{source.filename} · {source.year} · {source.pages} стр. · титульная страница {source.titlePage}</p>
        <details><summary>Контрольная сумма оригинала</summary><code>{source.sha256}</code></details>
      </li>)}
    </ul>
    {!sources.length && <p className="empty-message">Нет документов с таким названием.</p>}
  </section>
}
