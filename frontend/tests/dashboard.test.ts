import { afterEach, expect, it, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import DashboardPage from '@/features/analytics/pages/DashboardPage.vue'
import { adminApi } from '@/lib/api'
import { beijingDateRange, dashboardRanges, successRate } from '@/features/analytics/dashboard'

afterEach(() => vi.unstubAllGlobals())

it('按原型显示时间分段按钮，默认近 7 天并明确统计时区', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({})))
  const html = await renderToString(createSSRApp(DashboardPage))
  expect(html).toContain('aria-label="统计时间范围"')
  expect(html).toMatch(/aria-pressed="true"[^>]*>近 7 天<\/button>/)
  expect(html).toContain('近 3 天')
  expect(html).toContain('北京时间')
  expect(html).not.toContain('<select')
})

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
  expect(dashboardRanges.map(({ value }) => value)).toEqual(['today', 'last_3_days', 'last_7_days'])
})

it('成功率只按已结束的请求计算，无已结束请求时不显示零百分比', () => {
  expect(successRate({ total: 10, succeeded: 3, executing: 6 })).toBe(0.75)
  expect(successRate({ total: 1, succeeded: 0, executing: 1 })).toBeNull()
  expect(successRate({ total: 1, succeeded: 0, executing: 0 })).toBe(0)
})

it('执行记录时间范围跨越北京时间午夜时切换自然日', () => {
  expect(beijingDateRange(1, new Date('2027-01-02T15:59:00Z'))).toEqual({
    started_at: '2027-01-01T16:00:00.000Z',
    ended_at: '2027-01-02T16:00:00.000Z',
  })
  expect(beijingDateRange(3, new Date('2027-01-02T16:00:00Z'))).toEqual({
    started_at: '2026-12-31T16:00:00.000Z',
    ended_at: '2027-01-03T16:00:00.000Z',
  })
})
