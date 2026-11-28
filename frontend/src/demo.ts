import initialCall from '../../contracts/examples/call-detail.json'
import archivedCard from '../../contracts/examples/call-card.json'
import loginExample from '../../contracts/examples/login.json'
import type {
  CallCard,
  CallDetail,
  LoginResponse,
  Priority,
  Question,
  TriageEdit,
  User,
} from './types/contracts'

const dispatcher = (loginExample as LoginResponse).user
const supervisor: User = {
  ...dispatcher,
  id: '00000000-0000-4000-8000-000000000021',
  display_name: 'Супервайзер Демо',
  role: 'supervisor',
}
export const demoUsers = { dispatcher, supervisor }

const seed = initialCall as CallDetail
const questions: Question[] = [
  {
    id: 'q_breath',
    text: 'Есть ли одышка?',
    fact_code: 'shortness_of_breath',
    status: 'unanswered',
  },
  {
    id: 'q_pressure',
    text: 'Измеряли ли давление? Какие были показания?',
    fact_code: 'blood_pressure',
    status: 'unanswered',
  },
  ...seed.questions,
]
export const startingCall: CallDetail = { ...seed, questions }
export const priorityNames: Record<Priority, string> = {
  green: 'Зелёная зона',
  yellow: 'Жёлтая зона',
  red: 'Красная зона',
}

export const demoTurns = [
  {
    question: 'q_breath',
    code: 'shortness_of_breath',
    reply: 'Нет, одышки нет.',
    value: false,
    unit: null,
  },
  {
    question: 'q_pressure',
    code: 'blood_pressure',
    reply: 'Да, измеряли. Сто восемьдесят на сто десять.',
    value: { systolic: 180, diastolic: 110 },
    unit: 'mmHg',
  },
  {
    question: 'q_location',
    code: 'location',
    reply: 'Запишите демонстрационный адрес.',
    value: 'Демонстрационный адрес',
    unit: null,
  },
] as const

export function demoSnapshot(current: CallDetail, turnIndex: number): CallDetail {
  const turn = demoTurns[turnIndex]
  if (!turn || current.call.status !== 'active') return current
  const question = current.questions.find((item) => item.id === turn.question)
  const start = (current.transcript.at(-1)?.end_ms ?? 0) + 400
  const callerId = `00000000-0000-4000-8000-${String(42 + turnIndex * 2).padStart(12, '0')}`
  const dispatcherId = `00000000-0000-4000-8000-${String(41 + turnIndex * 2).padStart(12, '0')}`
  const inputRevision = current.analysis_input_revision + 1
  const transcriptRevision = current.transcript_revision + 2
  const allFacts = current.facts.filter((fact) => fact.code !== turn.code)

  return {
    ...current,
    revision: current.revision + 1,
    transcript_revision: transcriptRevision,
    analysis_revision: current.analysis_revision + 1,
    analysis_input_revision: inputRevision,
    analyzed_input_revision: inputRevision,
    analyzed_transcript_revision: transcriptRevision,
    transcript: [
      ...current.transcript,
      {
        id: dispatcherId,
        speaker: 'dispatcher',
        text: question?.text ?? 'Уточните, пожалуйста.',
        start_ms: start,
        end_ms: start + 1600,
        confidence: null,
      },
      {
        id: callerId,
        speaker: 'caller',
        text: turn.reply,
        start_ms: start + 2000,
        end_ms: start + 3900,
        confidence: null,
      },
    ],
    facts:
      turn.code === 'location'
        ? allFacts
        : [
            ...allFacts,
            {
              code: turn.code,
              status: 'known',
              value: turn.value,
              unit: turn.unit,
              source: 'ai',
              evidence_segment_ids: [callerId],
            },
          ],
    contact:
      turn.code === 'location' ? { ...current.contact, location: turn.value } : current.contact,
    questions: current.questions.map((item) =>
      item.id === turn.question ? { ...item, status: 'answered' } : item,
    ),
    suggestion: {
      ...current.suggestion,
      priority: 'yellow',
      status: 'ready',
      reasons: [
        'В этом учебном сценарии показана жёлтая категория. Диспетчер проверяет сведения и выбирает итоговую срочность.',
      ],
      evidence_segment_ids: [callerId],
    },
  }
}

export function mockUnavailable(current: CallDetail): CallDetail {
  if (current.call.status !== 'active') return current

  return {
    ...current,
    revision: current.revision + 1,
    suggestion: {
      ...current.suggestion,
      status: 'unavailable',
      priority: null,
      reasons: ['Сбой анализа в учебном сценарии. Срочность можно подтвердить вручную.'],
      evidence_segment_ids: [],
    },
  }
}

export function mockConfirm(current: CallDetail, edit: TriageEdit, user: User): CallDetail {
  if (
    edit.expected_revision !== current.revision ||
    edit.reviewed_analysis_revision !== current.analysis_revision ||
    user.id !== current.call.dispatcher_id ||
    current.call.status !== 'active'
  ) {
    return current
  }

  return {
    ...current,
    revision: current.revision + 1,
    call: { ...current.call, confirmed_priority: edit.priority },
    decision: {
      priority: edit.priority,
      reason: edit.reason,
      reviewed_analysis_revision: edit.reviewed_analysis_revision,
      decided_at: new Date().toISOString(),
      decided_by: user.id,
    },
  }
}

export interface ArchivedCall {
  snapshot: CallDetail
  card: CallCard
}

const sampleCard = archivedCard as CallCard
const earlierCallId = '00000000-0000-4000-8000-000000000026'
export const initialArchive: ArchivedCall = {
  snapshot: {
    ...seed,
    call: {
      ...seed.call,
      id: earlierCallId,
      status: 'completed',
      ended_at: sampleCard.created_at,
      confirmed_priority: sampleCard.priority,
    },
    speech_status: 'complete',
    decision: sampleCard.decision,
  },
  card: { ...sampleCard, call_id: earlierCallId },
}

export function archiveCall(snapshot: CallDetail): ArchivedCall | null {
  if (!snapshot.decision || snapshot.call.status !== 'active') return null
  const now = new Date().toISOString()
  const card: CallCard = {
    call_id: snapshot.call.id,
    created_at: now,
    contact: snapshot.contact,
    priority: snapshot.decision.priority,
    facts: snapshot.facts,
    missing_fact_codes: snapshot.facts
      .filter((fact) => fact.status !== 'known')
      .map((fact) => fact.code),
    decision: snapshot.decision,
    manual_override_reason:
      snapshot.suggestion.status === 'ready' ? null : snapshot.decision.reason,
    protocol_notes: ['Передать карточку бригаде после проверки диспетчером.'],
  }
  return {
    card,
    snapshot: {
      ...snapshot,
      revision: snapshot.revision + 1,
      call: { ...snapshot.call, status: 'completed', ended_at: now },
      speech_status: 'complete',
    },
  }
}
