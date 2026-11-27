import { afterEach, expect, it, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import DashboardPage from '@/pages/DashboardPage.vue'
import { adminApi } from '@/lib/api'
import { dashboardRanges, successRate } from '@/lib/dashboard'

afterEach(() => vi.unstubAllGlobals())

it('在刷新按钮旁提供时间下拉框，默认选中最近 7 天', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({})))
  const html = await renderToString(createSSRApp(DashboardPage))
  const select = html.match(/<select\b[^>]*>[\s\S]*?<\/select>/)?.[0]
  expect(select).toBeDefined()
  expect(select).toContain('aria-label="统计时间范围"')
  expect(select).toMatch(/<option[^>]*value="last_7_days"[^>]*selected[^>]*>最近 7 天<\/option>/)
  for (const { value, label } of dashboardRanges) {
    expect(select).toMatch(new RegExp(`<option[^>]*value="${value}"[^>]*>${label}</option>`))
  }
})

it('首页说明不单独标注统计时区', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({})))
  const html = await renderToString(createSSRApp(DashboardPage))
  expect(html).toContain('查看 SQL 请求趋势、对象使用量和当前待审批数量。')
  expect(html).not.toMatch(/香港时间|北京时间|UTC\+8/)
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
