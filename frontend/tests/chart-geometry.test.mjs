import assert from 'node:assert/strict'
import test from 'node:test'
import { chartGeometry } from '../src/chartGeometry.ts'

const point = (minute, score) => ({ measuredAt: new Date(Date.UTC(2026, 0, 1, 0, minute)).toISOString(), score })

test('chart uses real elapsed time and never bridges missing values', () => {
  const result = chartGeometry([point(30, 50), point(0, 10), point(1, null), point(10, 30)])
  assert.equal(result.x(0), 36)
  assert.equal(result.x(3), 596)
  assert(result.x(1) < 60)
  assert.equal((result.path.match(/M/g) ?? []).length, 2)
  assert.equal((result.path.match(/L/g) ?? []).length, 1)
  assert.equal(result.ticks.length, 5)
})

test('dense chart has bounded default markers while retaining the whole line', () => {
  const points = Array.from({ length: 300 }, (_, i) => point(i, i % 100))
  const result = chartGeometry(points)
  assert(result.markers.length <= 24)
  assert.equal((result.path.match(/L/g) ?? []).length, 299)
  assert.deepEqual(chartGeometry([]).ticks, [])
  assert.equal(chartGeometry([point(0, 50)]).x(0), 316)
})
