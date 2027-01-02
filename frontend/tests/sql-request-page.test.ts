import { expect, it, vi } from 'vitest'
import { createSSRApp, ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { renderToString } from 'vue/server-renderer'
import SqlRequestsPage from '@/features/execution/pages/SqlRequestsPage.vue'

const request = {
  request_id: 'request-fixture',
  status: 'succeeded',
  created_at: '2026-11-27T00:00:00Z',
  updated_at: '2026-11-27T00:00:01Z',
  elapsed_ms: 17,
}

vi.mock('@/lib/use-page', () => ({
  usePage: () => ({
    page: ref({ items: [request], total: 1, limit: 20, offset: 0 }),
    loading: ref(false),
    fault: ref(null),
  }),
}))

vi.mock('@/lib/use-record-detail', () => ({
  useRecordDetail: () => ({
    item: ref(request),
    isOpen: ref(true),
    loading: ref(false),
    fault: ref(null),
    close: vi.fn(),
  }),
}))

// Render the fields supplied by the page without the browser-only sheet portal.
vi.mock('@/components/RecordSheet.vue', async () => {
  const { h } = await import('vue')
  return {
    default: (props: { fields: { label: string }[] }) =>
      h(
        'dl',
        props.fields.map(({ label }) => h('dt', label)),
      ),
  }
})

it('执行列表和详情保留发生时间与耗时，不显示更新时间', async () => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', component: SqlRequestsPage }],
  })
  await router.push('/')
  const html = await renderToString(createSSRApp(SqlRequestsPage).use(router))
  const header = html.match(/<thead\b[^>]*>[\s\S]*?<\/thead>/)?.[0]
  expect(header).toContain('发生时间')
  expect(header).toContain('耗时')
  expect(html).toContain('<dt>发生时间</dt>')
  expect(html).toContain('<dt>耗时（毫秒）</dt>')
  expect(html).not.toContain('更新时间')
})
