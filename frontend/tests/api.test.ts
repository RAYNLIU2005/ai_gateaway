import { afterEach, describe, expect, it, vi } from 'vitest'
import { adminApi, list, mutate } from '@/lib/api'
import { createSession } from '@/lib/session'

const me = {
  id: 'admin-1',
  username: 'operator-fixture',
  role: 'operator',
  csrf_token: 'fixture-csrf',
}
function reply(value: unknown, status = 200): Response {
  return value === undefined ? new Response(null, { status }) : Response.json(value, { status })
}

afterEach(() => vi.unstubAllGlobals())

describe('管理 API 契约', () => {
  it('使用同源 cookie 和服务端分页，并正确编码请求 ID', async () => {
    const fetch = vi.fn().mockResolvedValue(reply({ items: [], total: 0, limit: 20, offset: 20 }))
    vi.stubGlobal('fetch', fetch)
    await list('sql-requests', { limit: 20, offset: 20, request_id: 'id? 1' })
    expect(fetch).toHaveBeenCalledWith(
      '/api/admin/sql-requests?limit=20&offset=20&request_id=id%3F+1',
      expect.objectContaining({
        mode: 'same-origin',
        credentials: 'same-origin',
        cache: 'no-store',
      }),
    )
    expect(new Headers(fetch.mock.calls[0]?.[1]?.headers).has('X-CSRF-Token')).toBe(false)
  })

  it('按应用、会话类型和错误码筛选 SQL 执行记录', async () => {
    const fetch = vi.fn().mockResolvedValue(reply({ items: [], total: 0, limit: 20, offset: 0 }))
    vi.stubGlobal('fetch', fetch)
    await list('sql-requests', {
      limit: 20,
      offset: 0,
      sql_request_filter: {
        app_id: 'app_fixture',
        chat_type: 'group',
        error_code: 'object_not_granted',
      },
    })
    const url = new URL(fetch.mock.calls[0]?.[0], 'https://example.test')
    expect(Object.fromEntries(url.searchParams)).toEqual({
      limit: '20',
      offset: '0',
      app_id: 'app_fixture',
      exact_app: 'true',
      chat_type: 'group',
      error_code: 'object_not_granted',
    })
  })

  it('审计列表在服务端分页和请求 ID 筛选前排除 SQL 执行事件', async () => {
    const fetch = vi.fn().mockResolvedValue(reply({ items: [], total: 0, limit: 20, offset: 20 }))
    vi.stubGlobal('fetch', fetch)
    await list('audit-events', { limit: 20, offset: 20, request_id: 'req-1' })
    const url = new URL(fetch.mock.calls[0]?.[0], 'https://example.test')
    expect(Object.fromEntries(url.searchParams)).toEqual({
      limit: '20',
      offset: '20',
      request_id: 'req-1',
      exclude_sql_execution: 'true',
    })
  })

  it('按应用筛选执行令牌，并保留精确令牌定位', async () => {
    const fetch = vi.fn().mockResolvedValue(reply({ items: [], total: 0, limit: 20, offset: 0 }))
    vi.stubGlobal('fetch', fetch)
    await list('execution-tokens', {
      limit: 20,
      offset: 0,
      record_id: 'token-1',
      token_app_id: 'cli_fixture',
    })
    expect(fetch.mock.calls[0]?.[0]).toBe(
      '/api/admin/gateway-apps/cli_fixture/tokens?limit=20&offset=0&record_id=token-1',
    )
  })

  it('检查应用权限时使用同源会话、CSRF 和空 JSON 请求体', async () => {
    const result = { scopes: [] }
    const fetch = vi.fn().mockResolvedValue(reply(result))
    vi.stubGlobal('fetch', fetch)
    const signal = new AbortController().signal
    await expect(
      adminApi.checkAppPermissions('cli_fixture', me.csrf_token, signal),
    ).resolves.toEqual(result)
    expect(fetch).toHaveBeenCalledWith(
      '/api/admin/gateway-apps/cli_fixture/check-permissions',
      expect.objectContaining({ method: 'POST', body: '{}', credentials: 'same-origin', signal }),
    )
    const headers = new Headers(fetch.mock.calls[0]?.[1]?.headers)
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(headers.get('X-CSRF-Token')).toBe(me.csrf_token)
  })

  it('编码 App 分类名称，并为分类变更附带 CSRF', async () => {
    const page = { items: [], total: 0, limit: 100, offset: 0 }
    const fetch = vi.fn().mockImplementation(() => reply(page))
    vi.stubGlobal('fetch', fetch)
    await adminApi.appCategories()
    await adminApi.createAppCategory({ name: '数据 分析' }, me.csrf_token)
    await adminApi.renameAppCategory('数据 分析', { name: '报表' }, me.csrf_token)
    await adminApi.deleteAppCategory('报表', me.csrf_token)
    expect(fetch.mock.calls.map(([path]) => path)).toEqual([
      '/api/admin/app-categories?limit=100&offset=0',
      '/api/admin/app-categories',
      '/api/admin/app-categories/%E6%95%B0%E6%8D%AE%20%E5%88%86%E6%9E%90',
      '/api/admin/app-categories/%E6%8A%A5%E8%A1%A8',
    ])
    expect(new Headers(fetch.mock.calls[1]?.[1]?.headers).get('X-CSRF-Token')).toBe(me.csrf_token)
  })

  it('按类型和关键词在服务端筛选主体，并使用联合键改名', async () => {
    const fetch = vi
      .fn()
      .mockImplementation(() => reply({ items: [], total: 0, limit: 20, offset: 0 }))
    vi.stubGlobal('fetch', fetch)
    await list('feishu-subjects', {
      limit: 20,
      offset: 0,
      subject_type: 'person',
      subject_search: '研发 A_%',
    })
    await adminApi.updateFeishuSubject('person', 'ou:test', { name: '测试人员' }, 'fixture')
    expect(fetch.mock.calls[0]?.[0]).toBe(
      '/api/admin/feishu-subjects?limit=20&offset=0&subject_type=person&search=%E7%A0%94%E5%8F%91+A_%25',
    )
    expect(fetch.mock.calls[1]?.[0]).toBe('/api/admin/feishu-subjects/person/ou%3Atest')
  })

  it('按主体、状态和授权来源在服务端筛选权限记录', async () => {
    const fetch = vi.fn().mockResolvedValue(reply({ items: [], total: 0, limit: 20, offset: 0 }))
    vi.stubGlobal('fetch', fetch)
    await list('permissions', {
      limit: 20,
      offset: 0,
      permission_filter: {
        subject_type: 'person',
        subject_search: '研发 A_%',
        status: 'active',
        source: 'approval',
      },
    })
    const url = new URL(fetch.mock.calls[0]?.[0], 'https://example.test')
    expect(Object.fromEntries(url.searchParams)).toEqual({
      limit: '20',
      offset: '0',
      subject_type: 'person',
      subject_search: '研发 A_%',
      status: 'active',
      source: 'approval',
    })
  })

  it('为当前飞书主体提交所选授权 ID 和 CSRF', async () => {
    const fetch = vi.fn().mockResolvedValue(reply(undefined, 204))
    vi.stubGlobal('fetch', fetch)
    const ids = ['a'.repeat(32), 'b'.repeat(32)]
    const signal = new AbortController().signal
    await adminApi.revokeSubjectGrants('group', 'oc:test', ids, me.csrf_token, signal)
    expect(fetch).toHaveBeenCalledWith(
      '/api/admin/feishu-subjects/group/oc%3Atest/object-grants/revoke',
      expect.objectContaining({ method: 'POST', body: JSON.stringify({ grant_ids: ids }), signal }),
    )
    expect(new Headers(fetch.mock.calls[0]?.[1]?.headers).get('X-CSRF-Token')).toBe(me.csrf_token)
  })

  it('登录不发送 CSRF；变更使用当前 me 的 CSRF；退出清除身份', async () => {
    const fresh = { ...me, csrf_token: 'fresh-fixture' }
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(reply({ ...me, csrf_token: 'login-fixture' }))
      .mockResolvedValueOnce(reply(me))
      .mockResolvedValueOnce(reply(fresh))
      .mockResolvedValueOnce(reply(undefined, 204))
      .mockResolvedValueOnce(reply(fresh))
      .mockResolvedValueOnce(reply(undefined, 204))
    vi.stubGlobal('fetch', fetch)
    const session = createSession()
    await session.login({ username: me.username, password: 'synthetic-password' })
    expect(new Headers(fetch.mock.calls[0]?.[1]?.headers).has('X-CSRF-Token')).toBe(false)
    expect(session.identity.value).toEqual({ id: me.id, username: me.username, role: me.role })
    await session.change((csrf) => mutate('DELETE', '/object-grants/grant-1', csrf))
    expect(fetch.mock.calls[2]?.[0]).toBe('/api/admin/auth/me')
    expect(fetch.mock.calls[3]?.[0]).toBe('/api/admin/object-grants/grant-1')
    expect(new Headers(fetch.mock.calls[3]?.[1]?.headers).get('X-CSRF-Token')).toBe(
      fresh.csrf_token,
    )
    await session.logout()
    expect(fetch.mock.calls[5]?.[0]).toBe('/api/admin/auth/logout')
    expect(new Headers(fetch.mock.calls[5]?.[1]?.headers).get('X-CSRF-Token')).toBe(
      fresh.csrf_token,
    )
    expect(session.identity.value).toBeNull()
  })

  it('把后端错误正文和请求 ID 传给 UI，不继续发出变更', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValue(
        reply({ error: { code: 'UNAUTHORIZED', message: '会话已失效', request_id: 'req-1' } }, 401),
      )
    vi.stubGlobal('fetch', fetch)
    const session = createSession()
    const action = vi.fn()
    await expect(session.change(action)).rejects.toMatchObject({
      status: 401,
      code: 'UNAUTHORIZED',
      requestId: 'req-1',
    })
    expect(action).not.toHaveBeenCalled()
    expect(session.identity.value).toBeNull()
  })
})

describe('会话失效与角色切换', () => {
  it('重新获取当前角色后停止旧表单，不发送变更', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(reply(me))
      .mockResolvedValueOnce(reply({ ...me, role: 'auditor' }))
    vi.stubGlobal('fetch', fetch)
    const session = createSession()
    const action = vi.fn()
    await session.refresh()
    await expect(session.change(action, undefined, 'manageFeishuSubjects')).rejects.toMatchObject({
      status: 403,
    })
    expect(action).not.toHaveBeenCalled()
    expect(session.identity.value?.role).toBe('auditor')
  })

  it('会话失效后不会将更早启动的列表数据交回旧视图', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(reply(me))
      .mockResolvedValueOnce(reply(undefined, 401))
    vi.stubGlobal('fetch', fetch)
    const session = createSession()
    await session.refresh()
    let finish: (value: unknown) => void = () => {}
    const old = session.read(
      () =>
        new Promise((resolve) => {
          finish = resolve
        }),
    )
    await expect(session.refresh()).rejects.toMatchObject({ status: 401 })
    expect(session.identity.value).toBeNull()
    finish({ items: ['fixture-record'] })
    await expect(old).rejects.toMatchObject({ name: 'AbortError' })
  })
})

it('keeps dashboard drilldown bounds and identity dimensions server-side', async () => {
  const fetch = vi.fn().mockResolvedValue(reply({ items: [], total: 0, limit: 20, offset: 0 }))
  vi.stubGlobal('fetch', fetch)
  const filters = {
    started_at: '2027-01-01T00:00:00+08:00',
    ended_at: '2027-01-02T00:00:00+08:00',
    subject_key: 'oc_a',
    sender_key: 'on_b',
    category: '测试',
    object_ref: 'pilot.orders',
    status: 'denied',
  }
  await list('sql-requests', { limit: 20, offset: 0, sql_request_filter: filters })
  expect(
    Object.fromEntries(new URL(fetch.mock.calls[0]?.[0], 'https://example.test').searchParams),
  ).toMatchObject(filters)
})
