import type { Dashboard, DashboardRange } from './contracts'

export const dashboardRanges = [
  { value: 'today', label: '今天' },
  { value: 'last_3_days', label: '近 3 天' },
  { value: 'last_7_days', label: '近 7 天' },
] as const satisfies readonly { value: DashboardRange; label: string }[]

export function successRate({
  total,
  succeeded,
  executing,
}: Pick<Dashboard['counts'], 'total' | 'succeeded' | 'executing'>): number | null {
  const finished = total - executing
  return finished ? succeeded / finished : null
}
