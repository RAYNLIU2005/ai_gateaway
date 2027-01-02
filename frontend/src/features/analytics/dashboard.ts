import type { Dashboard, DashboardRange } from '../../lib/contracts'

export const dashboardRanges = [
  { value: 'today', label: '今天', days: 1 },
  { value: 'last_3_days', label: '近 3 天', days: 3 },
  { value: 'last_7_days', label: '近 7 天', days: 7 },
] as const satisfies readonly { value: DashboardRange; label: string; days: number }[]

export function beijingDateRange(days: number, now = new Date()) {
  const dayMs = 86_400_000
  const offsetMs = 8 * 3_600_000
  const today = Math.floor((now.getTime() + offsetMs) / dayMs) * dayMs - offsetMs
  return {
    started_at: new Date(today - (days - 1) * dayMs).toISOString(),
    ended_at: new Date(today + dayMs).toISOString(),
  }
}

export function successRate({
  total,
  succeeded,
  executing,
}: Pick<Dashboard['counts'], 'total' | 'succeeded' | 'executing'>): number | null {
  const finished = total - executing
  return finished ? succeeded / finished : null
}
