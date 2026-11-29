import type { TranscriptSegment } from './types/contracts'

// The original PDFs are not embedded or served by the app.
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

// Source: the "Скрипт разговора — ключевые вопросы" sections of the supplied
// educational archive. These prompts collect reported observations.
const interviewReferences = {
  chest_pain: {
    title: 'Боль в груди',
    filename: '01_chest_pain.md',
    sha256: 'e41a40c37e030f96aa024c31c9de0776b9d14a47ee6c8c32c1acc5c2599af31c',
    questions: ['Где именно болит и куда отдаёт?', 'Боль сохраняется сейчас?', 'Известны ли болезни сердца?'],
  },
  stroke: {
    title: 'Внезапное нарушение речи или движений',
    filename: '02_stroke.md',
    sha256: 'f9f6bb47b2780477df263cb28c60de59ebf5fec7829c0245e5d553e046184563',
    questions: ['Когда последний раз человек был без этих симптомов?', 'Изменилась ли речь?', 'Симптомы сохраняются?'],
  },
  breathing_complaint: {
    title: 'Острое затруднение дыхания',
    filename: '04_dyspnea.md',
    sha256: '8c221f90ff44c206314ae2a9999b3fc88bfee73a5409903b0147e4d998207b6f',
    questions: ['Известны ли болезни лёгких?'],
  },
  consciousness_loss_report: {
    title: 'Обморок',
    filename: '08_fainting.md',
    sha256: 'e01557996f9d53eaea0d99959eaaf21e719521b5ade67ed77084766ceea2b60f',
    questions: ['Что предшествовало падению?', 'Были ли подобные эпизоды?'],
  },
} as const

export function callReferenceReading(scenario: string | null, transcript: TranscriptSegment[]) {
  const callerText = transcript.filter(segment => segment.speaker === 'caller').map(segment => segment.text).join('\n')
  const stroke = /(?<!\p{L})инсульт(?:а|у|ом|е|ы|ов)?(?!\p{L})/iu.test(callerText)
  const infarction = /(?<!\p{L})инфаркт(?:а|у|ом|е|ы|ов)?(?!\p{L})/iu.test(callerText)
  const keys = new Set<string>()
  if (scenario && scenario !== 'stroke' && Object.hasOwn(interviewReferences, scenario)) keys.add(scenario)
  if (stroke) keys.add('stroke')
  const materials = Array.from(keys, key => interviewReferences[key as keyof typeof interviewReferences])
  const documents = referenceSources.filter(source =>
    (stroke && (source.id === 'kr814_1' || source.id === 'kr523_3')) ||
    (infarction && source.id === 'kr157_5'))
  return { materials, documents }
}

// Section and printed-page numbers checked against the supplied originals' contents.
export const referenceSections: Partial<Record<string, { title: string; page: number }[]>> = {
  kr814_1: [
    { title: 'Термины и определения', page: 7 },
    { title: 'Жалобы и анамнез (§ 2.1)', page: 29 },
  ],
  kr523_3: [
    { title: 'Термины и определения', page: 5 },
    { title: 'Жалобы и анамнез (§ 2.1)', page: 17 },
  ],
}
