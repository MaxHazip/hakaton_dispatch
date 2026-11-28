import dashboardExample from '../../contracts/examples/dashboard.json'
import personalExample from '../../contracts/examples/personal-stress.json'
import type { Dashboard, PersonalStress, StressPoint, Workload } from './types/contracts'

const personal = personalExample as PersonalStress
const group = dashboardExample as Dashboard
const scores = [28, 36, 45, 41, 69, 52, 58, 76, 83, 64, null]
const shiftStart = Date.parse('2026-11-28T04:00:00Z')

function makePoint(score: number | null, index: number): StressPoint {
  const measured_at = new Date(shiftStart + index * 40 * 60_000).toISOString()
  if (score === null) {
    return {
      measured_at,
      result: {
        ...personal.current!.result,
        factors: [{ code: 'audio_quality', contribution: 0, explanation: 'Недостаточно пригодных фрагментов речи для оценки.' }],
      },
    }
  }
  const zone = score >= 70 ? 'red' : score >= 40 ? 'yellow' : 'green'
  const workload = Math.round(score * .55)
  return {
    measured_at,
    result: {
      score,
      zone,
      status: 'ready',
      quality: 'good',
      method_version: 'demo-v1',
      factors: [
        { code: 'workload', contribution: workload, explanation: 'Число и сложность вызовов, время с начала смены.' },
        { code: 'speech', contribution: score - workload, explanation: 'Изменение темпа, высоты голоса и интонации в учебном примере.' },
      ],
    },
  }
}

export const stressTimeline = scores.map(makePoint)
export const firstStressIndex = 6

export function demoWorkload(point: StressPoint, index: number): Workload {
  return {
    shift_id: personal.shift_id!,
    measured_at: point.measured_at,
    shift_elapsed_seconds: index * 40 * 60,
    calls_last_60m: Math.min(index, 5),
    calls_this_shift: 3 + index * 3,
    active_call_seconds: 65,
    high_priority_calls_last_60m: Math.max(0, index - 5),
  }
}

export function demoSpeechSignals(index: number) {
  if (stressTimeline[index].result.score === null) return null
  return {
    pace: 132 + index * 6,
    tone: 141 + index * 3,
    intonationSpread: 19 + index * 2,
  }
}

export const demoDepartments = [
  {
    name: 'Центральное',
    dashboard: group,
  },
  {
    name: 'Северное',
    dashboard: {
      ...group,
      summary: {
        ...group.summary,
        department_id: 'demo-north',
        active_dispatchers: 8,
        calls_this_shift_total: 31,
        green_count: 5,
        yellow_count: 2,
        red_count: 0,
        unknown_count: 1,
        mean_score: 38,
      },
      history: [],
      alerts: [],
    } satisfies Dashboard,
  },
  {
    name: 'Выездная группа',
    dashboard: {
      ...group,
      summary: {
        ...group.summary,
        department_id: 'demo-field',
        active_dispatchers: 3,
        calls_this_shift_total: 9,
        green_count: null,
        yellow_count: null,
        red_count: null,
        unknown_count: null,
        mean_score: null,
        suppressed: true,
      },
      history: [],
      alerts: [],
    } satisfies Dashboard,
  },
]
