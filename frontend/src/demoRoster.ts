import type { Zone } from './types/contracts'

// Local demo-only API extension; never used for real employee assessments.
export interface DemoRoster {
  department_name: string
  measured_at: string
  items: { name: string; seat: number; score: number | null; zone: Zone }[]
}
