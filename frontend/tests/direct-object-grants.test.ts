import { afterEach, describe, expect, it, vi } from 'vitest'
import { can } from '@/lib/access'
import { adminApi, list } from '@/lib/api'
import {
  buildDirectGrantInput,
  grantScopeKey,
  initialGrantScope,
  updateGrantSelection,
  updateGrantPageSelection,
} from '@/lib/direct-object-grants'

const scope = { app_id: 'fixture:app', tenant_key: 'fixture-tenant' }
const other = { app_id: 'other:app' }

const item = (
  object_name: string,
  direct_grant_state: 'registered' | 'review_required' | 'unsupported' = 'registered',
) => ({
  schema: 'pilot',
  object_name,
  kind: 'table',
  direct_grant_state,
  usage_count: 0,
  registered: direct_grant_state === 'registered',
  discovered: true,
})

afterEach(() => vi.unstubAllGlobals())

describe('飞书主体批量授权', () => {
  it('只有一个范围时自动带入，零个或多个时不预选', () => {
    expect(initialGrantScope([])).toBe('')
    expect(initialGrantScope([scope])).toBe(grantScopeKey(scope))
    expect(initialGrantScope([scope, other])).toBe('')
    expect(grantScopeKey(scope)).not.toBe(grantScopeKey(other))
  })

  it('跨页保留选择，限制为 50 个对象且移除时不影响其他选择', () => {
    let selected = new Map()
    for (let row = 0; row < 51; row++) {
      selected = updateGrantSelection(selected, item(`t${row}`), true)
    }
    expect([...selected.values()].map((row) => row.object_name)).toEqual(
      Array.from({ length: 50 }, (_, row) => `t${row}`),
    )
    selected = updateGrantSelection(selected, item('t0'), false)
    expect([...selected.values()].map((row) => row.object_name)).toEqual(
      Array.from({ length: 49 }, (_, row) => `t${row + 1}`),
    )
  })

  it('只向主体的直接授权接口提交范围和对象，不发起审批', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json([scope]))
      .mockResolvedValueOnce(Response.json({ created: 2, existing: 0 }, { status: 201 }))
    vi.stubGlobal('fetch', fetch)
    expect(await adminApi.directGrantScopes()).toEqual([scope])
    const objects = ['orders', 'order_summary'].map((object_name) => ({
      schema: 'pilot',
      object_name,
    }))
    const body = { ...scope, objects }
    await expect(
      adminApi.createDirectGrants('group', 'oc:test', body, 'fixture-csrf'),
    ).resolves.toEqual({
      created: 2,
      existing: 0,
    })
    expect(fetch.mock.calls[0]?.[0]).toBe('/api/admin/object-grants/scopes')
    expect(fetch.mock.calls[1]?.[0]).toBe(
      '/api/admin/feishu-subjects/group/oc%3Atest/object-grants',
    )
    expect(JSON.parse(fetch.mock.calls[1]?.[1]?.body)).toEqual(body)
    expect(new Headers(fetch.mock.calls[1]?.[1]?.headers).get('X-CSRF-Token')).toBe('fixture-csrf')
  })

  it('不允许勾选不支持的对象，未登记对象需要明确确认才可提交', () => {
    const blocked = updateGrantSelection(new Map(), item('blocked', 'unsupported'), true)
    expect(blocked.size).toBe(0)
    const legacy = { ...item('legacy'), direct_grant_state: undefined }
    expect(updateGrantSelection(blocked, legacy, true).size).toBe(0)
    const selected = updateGrantSelection(blocked, item('candidate', 'review_required'), true)
    expect(buildDirectGrantInput(scope, selected, false)).toBeUndefined()
    expect(buildDirectGrantInput(scope, selected, true)).toEqual({
      app_id: scope.app_id,
      objects: [{ schema: 'pilot', object_name: 'candidate' }],
      confirm_catalog_review: true,
    })
    const registered = updateGrantSelection(blocked, item('orders'), true)
    expect(buildDirectGrantInput(scope, registered, false)).toEqual({
      app_id: scope.app_id,
      objects: [{ schema: 'pilot', object_name: 'orders' }],
    })
  })

  it('从发现目录请求分页和搜索，而非只查询登记清单', async () => {
    const fetch = vi.fn().mockResolvedValue(
      Response.json({
        items: [],
        total: 0,
        limit: 10,
        offset: 0,
        sync: { status: 'pending' },
      }),
    )
    vi.stubGlobal('fetch', fetch)
    await list('object-catalog', {
      limit: 10,
      offset: 0,
      catalog_schema: 'pilot',
      catalog_search: 'order_',
    })
    const url = new URL(fetch.mock.calls[0]?.[0], 'http://localhost')
    expect(url.pathname).toBe('/api/admin/object-catalog')
    expect(url.searchParams.get('schema')).toBe('pilot')
    expect(url.searchParams.get('search')).toBe('order_')
  })

  it('全选当前页跳过不可授权项，取消当前页不影响其它页', () => {
    const outside = item('outside')
    const initial = updateGrantSelection(new Map(), outside, true)
    const current = [
      item('ready'),
      item('candidate', 'review_required'),
      item('blocked', 'unsupported'),
      { ...item('legacy'), direct_grant_state: undefined },
    ]
    const selected = updateGrantPageSelection(initial, current, true)
    expect([...selected.values()].map((row) => row.object_name)).toEqual([
      'outside',
      'ready',
      'candidate',
    ])
    expect(buildDirectGrantInput(scope, selected, false)).toBeUndefined()
    expect(updateGrantPageSelection(selected, current, false)).toEqual(initial)
  })

  it('全选大页最多填满剩余名额，按当前页顺序加入', () => {
    const initial = updateGrantSelection(new Map(), item('outside'), true)
    const current = Array.from({ length: 100 }, (_, i) => item(`row_${i}`))
    const selected = updateGrantPageSelection(initial, current, true)
    expect(selected.size).toBe(50)
    expect([...selected.values()].at(-1)?.object_name).toBe('row_48')
    expect(updateGrantPageSelection(selected, current, false)).toEqual(initial)
  })

  it('已授权的对象不能单独选择或全选提交', () => {
    const existing = { ...item('orders'), granted: true }
    expect(updateGrantSelection(new Map(), existing, true).size).toBe(0)
    expect(updateGrantPageSelection(new Map(), [existing], true).size).toBe(0)
  })

  it('主体授权列表和筛选目录分别使用主体路径及精确范围', async () => {
    const fetch = vi
      .fn()
      .mockImplementation(() =>
        Promise.resolve(Response.json({ items: [], total: 0, limit: 20, offset: 0 })),
      )
    vi.stubGlobal('fetch', fetch)
    const grant_subject = { subject_type: 'person' as const, subject_id: 'ou:abc' }
    await list('subject-object-grants', { limit: 20, offset: 0, grant_subject })
    await list('subject-object-catalog', {
      limit: 20,
      offset: 0,
      grant_subject,
      grant_catalog: { ...scope, grant_status: 'granted' },
      catalog_schema: 'pilot',
    })
    const urls = fetch.mock.calls.map(([url]) => new URL(url, 'http://localhost'))
    expect(urls.map((url) => url.pathname)).toEqual([
      '/api/admin/feishu-subjects/person/ou%3Aabc/object-grants',
      '/api/admin/feishu-subjects/person/ou%3Aabc/object-catalog',
    ])
    expect(Object.fromEntries(urls[1]!.searchParams)).toEqual({
      limit: '20',
      offset: '0',
      app_id: scope.app_id,
      grant_status: 'granted',
      schema: 'pilot',
    })
  })

  it('只向所有者开放直接授权', () => {
    expect(can('owner', 'directGrant')).toBe(true)
    for (const role of ['operator', 'approver', 'auditor'] as const) {
      expect(can(role, 'directGrant')).toBe(false)
    }
  })
})
