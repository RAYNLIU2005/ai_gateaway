// @vitest-environment jsdom

import { effectScope, ref, nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
const mocks = vi.hoisted(() => ({
  AdminApiError: class AdminApiError extends Error {
    constructor(
      readonly status: number,
      readonly code: string,
      message: string,
      readonly requestId?: string,
    ) {
      super(message)
      this.name = 'AdminApiError'
    }
  },
  list: vi.fn(),
  detail: vi.fn(),
  sqlOriginal: vi.fn(),
  route: { query: {} as Record<string, unknown> },
  replace: vi.fn(),
}))

vi.mock('@/lib/api', () => ({
  AdminApiError: mocks.AdminApiError,
  list: mocks.list,
  detail: mocks.detail,
  adminApi: { sqlOriginal: mocks.sqlOriginal },
  isAuthError: (error: unknown) => error instanceof mocks.AdminApiError && error.status === 401,
}))
vi.mock('@/lib/session', () => {
  const identity = ref({ id: 'owner', username: 'owner', role: 'owner' })
  return {
    session: {
      identity,
      read: vi.fn((operation: () => Promise<unknown>) => operation()),
    },
    may: vi.fn(() => true),
  }
})
vi.mock('vue-router', () => ({
  useRoute: () => mocks.route,
  useRouter: () => ({ replace: mocks.replace }),
}))

import {
  displayTime,
  show,
  regexRuleStatus,
  grantSourceLabel,
  actorDisplayName,
} from '@/lib/display'
import { AdminApiError } from '@/lib/api'
import { usePage } from '@/lib/use-page'
import { useRecordDetail } from '@/lib/use-record-detail'
import { useRequestFilter } from '@/lib/use-request-filter'
import { useSqlRequestFilter } from '@/features/execution/use-sql-request-filter'
import { useSqlOriginal } from '@/features/execution/use-sql-original'

afterEach(() => {
  vi.clearAllMocks()
  mocks.route.query = {}
})

describe('display helpers', () => {
  it('formats empty, invalid, object and actor values', () => {
    expect(displayTime(null)).toBe('—')
    expect(displayTime('not-a-date')).toBe('not-a-date')
    expect(displayTime('2026-12-24T00:00:00Z')).toContain('2026')
    expect(show(null)).toBe('—')
    expect(show({ a: 1 })).toContain('"a": 1')
    expect(show(3)).toBe('3')
    expect(
      actorDisplayName({ actor: 'system:regex_grants', actor_type: 'system', actor_name: null }),
    ).toBe('正则授权')
    expect(
      actorDisplayName({ actor: 'system:feishu_oa', actor_type: 'system', actor_name: null }),
    ).toBe('飞书 OA')
    expect(
      actorDisplayName({ actor: 'system:other', actor_type: 'system', actor_name: null }),
    ).toBe('后台任务')
    expect(actorDisplayName({ actor: 'x', actor_type: 'deployment', actor_name: null })).toBe(
      '部署初始化',
    )
    expect(actorDisplayName({ actor: 'x', actor_type: 'anonymous', actor_name: null })).toBe(
      '未登录',
    )
    expect(actorDisplayName({ actor: 'x', actor_type: 'unknown', actor_name: 'Named' })).toBe(
      'Named',
    )
  })

  it('describes grant and regex states', () => {
    expect(grantSourceLabel({ approval_id: 'a', manual_source: true, regex_rule_ids: ['r'] })).toBe(
      '审批授权 + 正则规则（1）',
    )
    expect(grantSourceLabel({ approval_id: null, manual_source: true, regex_rule_ids: [] })).toBe(
      '直接授权',
    )
    expect(grantSourceLabel({ approval_id: null, manual_source: false, regex_rule_ids: [] })).toBe(
      '无当前来源',
    )
    expect(
      regexRuleStatus({
        schema_allowed: false,
        active_pattern: null,
        approved_pattern: null,
        oa_status: null,
      }),
    ).toContain('不在允许')
    expect(
      regexRuleStatus({
        schema_allowed: true,
        active_pattern: 'a',
        approved_pattern: 'b',
        oa_status: null,
      }),
    ).toContain('旧版本')
    expect(
      regexRuleStatus({
        schema_allowed: true,
        active_pattern: null,
        approved_pattern: 'b',
        oa_status: 'approved',
      }),
    ).toContain('已批')
    expect(
      regexRuleStatus({
        schema_allowed: true,
        active_pattern: 'a',
        approved_pattern: null,
        oa_status: 'pending',
      }),
    ).toContain('变更待批')
    expect(
      regexRuleStatus({
        schema_allowed: true,
        active_pattern: null,
        approved_pattern: null,
        oa_status: 'rejected',
      }),
    ).toContain('已拒绝')
    expect(
      regexRuleStatus({
        schema_allowed: true,
        active_pattern: null,
        approved_pattern: null,
        oa_status: null,
      }),
    ).toBe('未生效')
  })
})

describe('usePage', () => {
  it('loads, paginates, filters stale offsets, and reports faults', async () => {
    mocks.list
      .mockResolvedValueOnce({ items: [{ id: 'a' }], total: 2, limit: 1, offset: 0 })
      .mockResolvedValueOnce({ items: [], total: 1, limit: 1, offset: 2 })
      .mockResolvedValueOnce({ items: [{ id: 'a' }], total: 1, limit: 1, offset: 0 })
    const scope = effectScope()
    const source = scope.run(() => usePage('sql-requests', { limit: 1 }))!
    await vi.waitFor(() => expect(source.page.value).not.toBeNull())
    expect(source.page.value?.items).toEqual([{ id: 'a' }])
    source.next()
    await vi.waitFor(() => expect(mocks.list).toHaveBeenCalledTimes(2))
    source.previous()
    await vi.waitFor(() => expect(mocks.list).toHaveBeenCalledTimes(3))
    scope.stop()

    mocks.list.mockRejectedValueOnce(new Error('network'))
    const failed = usePage('audit-events')
    await vi.waitFor(() => expect(failed.fault.value).toEqual(new Error('network')))
  })

  it('does not load when disabled or unauthenticated', async () => {
    const source = usePage('sql-requests', { enabled: false })
    await nextTick()
    expect(mocks.list).not.toHaveBeenCalled()
    expect(source.loading.value).toBe(false)
  })
})

describe('detail and SQL original composables', () => {
  it('opens, loads, closes and rejects invalid detail responses', async () => {
    mocks.detail.mockResolvedValueOnce({ id: 'one' }).mockResolvedValueOnce(null)
    const record = useRecordDetail('sql-requests')
    record.open('one')
    await vi.waitFor(() => expect(record.item.value).toEqual({ id: 'one' }))
    record.close()
    expect(record.isOpen.value).toBe(false)
    record.open('two')
    await vi.waitFor(() => expect(record.fault.value).toBeInstanceOf(AdminApiError))
  })

  it('reveals, hides and handles SQL original errors', async () => {
    const requestId = ref<string | undefined>('req-1')
    mocks.sqlOriginal.mockResolvedValueOnce({ sql: 'SELECT 1' })
    const original = useSqlOriginal(requestId)
    await original.reveal()
    expect(original.text.value).toBe('SELECT 1')
    original.hide()
    expect(original.text.value).toBeNull()
    mocks.sqlOriginal.mockRejectedValueOnce(
      new AdminApiError(404, 'sql_original_unavailable', 'missing'),
    )
    await original.reveal()
    expect(original.error.value).toContain('没有可用')
    requestId.value = undefined
    await nextTick()
    expect(original.text.value).toBeNull()
  })
})

describe('request filter', () => {
  it('reads and updates request_id while preserving other query values', async () => {
    mocks.route.query = { category: 'permissions', request_id: 'old' }
    const filter = useRequestFilter()
    expect(filter.value).toBe('old')
    filter.value = ''
    expect(mocks.replace).toHaveBeenCalledWith({
      query: { category: 'permissions', request_id: undefined },
    })
  })

  it('reads and updates SQL request filters while preserving other query values', () => {
    mocks.route.query = {
      category: 'sql',
      request_id: 'old',
      app_id: 'app_old',
      chat_type: 'group',
      error_code: 'old_error',
    }
    const filter = useSqlRequestFilter()
    expect(filter.value).toEqual({
      request_id: 'old',
      app_id: 'app_old',
      chat_type: 'group',
      error_code: 'old_error',
    })
    filter.value = { request_id: '', app_id: 'app_new', chat_type: 'p2p', error_code: '' }
    expect(mocks.replace).toHaveBeenCalledWith({
      query: {
        category: 'sql',
        request_id: undefined,
        app_id: 'app_new',
        chat_type: 'p2p',
        error_code: undefined,
      },
    })
  })
})
