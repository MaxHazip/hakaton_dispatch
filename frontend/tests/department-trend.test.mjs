import assert from 'node:assert/strict'
import test from 'node:test'
import { departmentTrend } from '../src/departmentTrend.ts'

const at = minute => `2026-11-28T12:${String(minute).padStart(2, '0')}:00Z`
const point = (minute, score, suppressed = false) => ({ measured_at: at(minute), mean_score: score, suppressed })

test('live department chart uses only published aggregate history and preserves gaps', () => {
  assert.deepEqual(departmentTrend([{ history: [point(5, 83, true), point(0, 12), point(10, null)] }]), [
    { measuredAt: at(0), score: 12 }, { measuredAt: at(5), score: null }, { measuredAt: at(10), score: null },
  ])
  assert.deepEqual(departmentTrend([]), [])
  assert.deepEqual(departmentTrend([{ history: [] }]), [])
})

test('combined demo graph does not disclose suppressed or partial group values', () => {
  const a = { history: [point(0, 20), point(5, 40), point(10, 60)] }
  const b = { history: [point(0, 30), point(5, 80, true)] }
  assert.deepEqual(departmentTrend([a, b]), [
    { measuredAt: at(0), score: 25 }, { measuredAt: at(5), score: null }, { measuredAt: at(10), score: null },
  ])
})
