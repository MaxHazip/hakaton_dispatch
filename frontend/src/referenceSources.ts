// Bibliographic metadata only. The original PDFs are not embedded or served by the app.
export const referenceSources = [
  { id: 'kr814_1', filename: 'КР814_1.pdf', title: 'Ишемический инсульт и транзиторная ишемическая атака', year: 2024, pages: 385, sha256: 'c99e8f1972806b7296a83540cb56de08a02839def651a1e5c8f40839f143dbe0', titlePage: 1 },
  { id: 'kr523_3', filename: 'КР523_3.pdf', title: 'Геморрагический инсульт', year: 2025, pages: 174, sha256: '73011a5acce444d9fc1e81efd02554e276499c13a4fd8ffe5a4c22445a3c61e7', titlePage: 1 },
  { id: 'kr157_5', filename: 'КР157_5.pdf', title: 'Острый инфаркт миокарда с подъемом сегмента ST электрокардиограммы', year: 2024, pages: 216, sha256: '0a840e2efe5c612b974052fb386830fc40c616588c1e50743b9f0b65857120f7', titlePage: 1 },
  { id: 'kr1095_1', filename: 'КР1095_1.pdf', title: 'Мастоцитозы', year: 2026, pages: 69, sha256: '0951154acadf8184e1df2de534d9f929556138652cd24b0b7dfa59fb4582873f', titlePage: 1 },
] as const

const normalize = (value: string) => value.toLocaleLowerCase('ru-RU').replaceAll('ё', 'е').trim()

export function searchReferenceSources(query: string) {
  const words = normalize(query).split(/\s+/).filter(Boolean)
  return referenceSources.filter(source => {
    const text = normalize(`${source.title} ${source.filename} ${source.year}`)
    return words.every(word => text.includes(word))
  })
}
