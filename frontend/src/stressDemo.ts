import dashboardExample from '../../contracts/examples/dashboard.json'
import personalExample from '../../contracts/examples/personal-stress.json'
import type {
  Dashboard,
  DepartmentPoint,
  PersonalStress,
  StressPoint,
  Workload,
  Zone,
} from './types/contracts'

const personal = personalExample as PersonalStress
const group = dashboardExample as Dashboard
const scores = [28, 36, 45, 41, 69, 52, 58, 76, 83, 64, null]
const shiftStart = Date.parse('2026-11-28T04:00:00Z')

function demoStressZone(score: number | null): Zone {
  if (score === null) return 'unknown'
  return score >= 70 ? 'red' : score >= 40 ? 'yellow' : 'green'
}

function makePoint(score: number | null, index: number): StressPoint {
  const measured_at = new Date(shiftStart + index * 40 * 60_000).toISOString()
  if (score === null) {
    return {
      measured_at,
      result: {
        ...personal.current!.result,
        factors: [
          {
            code: 'audio_quality',
            contribution: 0,
            explanation: 'Недостаточно пригодных фрагментов речи для оценки.',
          },
        ],
      },
    }
  }
  const workload = Math.round(score * 0.55)
  return {
    measured_at,
    result: {
      score,
      zone: demoStressZone(score),
      status: 'ready',
      quality: 'good',
      method_version: 'demo-v1',
      factors: [
        {
          code: 'workload',
          contribution: workload,
          explanation: 'Число и сложность вызовов, время с начала смены.',
        },
        {
          code: 'speech',
          contribution: score - workload,
          explanation: 'Изменение темпа, высоты голоса и интонации в учебном примере.',
        },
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

function makeDepartmentHistory(scores: (number | null)[]): DepartmentPoint[] {
  const lastTime = Date.parse(group.summary.measured_at)
  return scores.map((mean_score, index) => ({
    measured_at: new Date(lastTime - (scores.length - index) * 60 * 60_000).toISOString(),
    mean_score,
    suppressed: false,
  }))
}

export const demoDepartments = [
  {
    name: 'Центральное',
    dashboard: {
      ...group,
      history: [...makeDepartmentHistory([34, 42, 73, 56, 83, 66, 74]), ...group.history],
    },
    profiles: [
      { name: 'Анна Сергеевна', seat: 101, score: 34 },
      { name: 'Дмитрий Андреевич', seat: 102, score: 39 },
      { name: 'Мария Викторовна', seat: 103, score: 65 },
      { name: 'Алексей Игоревич', seat: 104, score: 69 },
      { name: 'Елена Павловна', seat: 105, score: 86 },
      { name: 'Ольга Николаевна', seat: 106, score: 91 },
    ],
  },
  {
    name: 'Северное',
    profiles: [
      { name: 'Ирина Михайловна', seat: 201, score: 22 },
      { name: 'Павел Олегович', seat: 202, score: 26 },
      { name: 'Татьяна Юрьевна', seat: 203, score: 28 },
      { name: 'Никита Романович', seat: 204, score: 32 },
      { name: 'Светлана Дмитриевна', seat: 205, score: 35 },
      { name: 'Артём Евгеньевич', seat: 206, score: 58 },
      { name: 'Вера Александровна', seat: 207, score: 65 },
      { name: 'Кирилл Денисович', seat: 208, score: null },
    ],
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
      history: [
        ...makeDepartmentHistory([24, 32, 58, 43, null, 54, 47]),
        {
          measured_at: group.summary.measured_at,
          mean_score: 38,
          suppressed: false,
        },
      ],
      alerts: [],
    } satisfies Dashboard,
  },
]

export function demoDepartmentTrend(dashboards: Dashboard[]) {
  const byTime = new Map<string, number[]>()
  for (const { history } of dashboards) {
    for (const point of history) {
      const values = byTime.get(point.measured_at) ?? []
      if (!point.suppressed && point.mean_score !== null) values.push(point.mean_score)
      byTime.set(point.measured_at, values)
    }
  }

  return [...byTime]
    .sort(([a], [b]) => Date.parse(a) - Date.parse(b))
    .map(([measuredAt, values]) => ({
      measuredAt,
      score:
        values.length === dashboards.length
          ? values.reduce((sum, value) => sum + value, 0) / values.length
          : null,
    }))
}

export const demoRoster = demoDepartments.flatMap(({ name, dashboard, profiles }) =>
  profiles.map((profile) => ({
    ...profile,
    departmentName: name,
    departmentId: dashboard.summary.department_id,
    zone: demoStressZone(profile.score),
  })),
)
