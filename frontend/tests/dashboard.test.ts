import { afterEach, expect, it, vi } from 'vitest'
import { adminApi } from '@/lib/api'
import { dashboardRanges, successRate } from '@/lib/dashboard'

afterEach(() => vi.unstubAllGlobals())

it('按所选时间读取同源统计，并可取消过时的请求', async () => {
  const fetch = vi.fn().mockImplementation(() => Response.json({}))
  vi.stubGlobal('fetch', fetch)
  const signal = new AbortController().signal
  for (const { value } of dashboardRanges) {
    await adminApi.dashboard(value, signal)
    expect(fetch).toHaveBeenLastCalledWith(
      `/api/admin/dashboard?range=${value}`,
      expect.objectContaining({
        method: 'GET',
        credentials: 'same-origin',
        cache: 'no-store',
        signal,
      }),
    )
  }
  expect(dashboardRanges.map(({ value }) => value)).toEqual([
    'today',
    'yesterday',
    'last_7_days',
    'last_30_days',
  ])
})

it('成功率只按已结束的请求计算，无已结束请求时不显示零百分比', () => {
  expect(successRate({ total: 10, succeeded: 3, executing: 6 })).toBe(0.75)
  expect(successRate({ total: 1, succeeded: 0, executing: 1 })).toBeNull()
  expect(successRate({ total: 1, succeeded: 0, executing: 0 })).toBe(0)
})
