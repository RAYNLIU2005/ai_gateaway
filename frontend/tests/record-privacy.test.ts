import { effectScope, ref } from 'vue'
import { useSqlOriginal } from '@/features/execution/use-sql-original'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { list } from '@/lib/api'
import { session } from '@/lib/session'
import { useRecordDetail } from '@/lib/use-record-detail'

const sqlSummary = {
  request_id: 'req',
  agent_name: 'fixture',
  app_id: 'app-fixture',
  app_name: 'Fixture App',
  chat_type: null,
  status: 'success',
  error_code: null,
  row_count: 4,
  elapsed_ms: 5,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:01Z',
}
const auditSummary = {
  id: 42,
  request_id: null,
  actor: 'administrator:fixture-admin',
  actor_type: 'administrator',
  actor_id: 'fixture-admin',
  actor_name: 'fixture',
  action: 'event',
  resource: 'fixture',
  created_at: sqlSummary.created_at,
}
const approvalSummary = {
  id: 'approval-fixture',
  subject_type: 'group',
  app_id: 'app-fixture',
  subject_id: 'chat-fixture',
  status: 'pending',
  requested_by: 'other-admin',
  oa_status: null,
  created_at: sqlSummary.created_at,
  decided_at: null,
  updated_at: null,
}
const detailFields = { details: { fixture: true } }
const auth = {
  id: 'fixture-admin',
  username: 'fixture',
  role: 'auditor',
  csrf_token: 'fixture-csrf',
}

afterEach(() => vi.unstubAllGlobals())

describe('列表仅保留摘要，显式查询详情', () => {
  it.each([
    [
      'sql-requests',
      sqlSummary,
      {
        chat_id: 'fixture-chat',
        sender_open_id: 'fixture-user',
        sql_fingerprint: 'fixture-fingerprint',
        sql: '-- synthetic fixture',
      },
    ],
    ['audit-events', auditSummary, detailFields],
    ['permission-changes', auditSummary, detailFields],
    [
      'approvals',
      approvalSummary,
      { objects: [], reason: 'fixture-reason', decided_by: null, decision_reason: null },
    ],
  ] as const)('只保留 %s 列表契约字段', async (name, summary, extra) => {
    const fetch = vi
      .fn()
      .mockResolvedValue(
        Response.json({ items: [{ ...summary, ...extra }], total: 1, limit: 20, offset: 0 }),
      )
    vi.stubGlobal('fetch', fetch)
    const page = await list(name, { limit: 20, offset: 0 })
    expect(page.items).toEqual([summary])
    expect(fetch.mock.calls).toHaveLength(1)
  })

  it('原文需所有者显式请求，切换或关闭记录会丢弃旧响应', async () => {
    const scope = effectScope()
    const id = ref<string | undefined>('req')
    let delayed: (response: Response) => void = () => {}
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json(auth))
      .mockResolvedValueOnce(Response.json({ ...auth, role: 'owner' }))
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            delayed = resolve
          }),
      )
      .mockResolvedValueOnce(Response.json({ sql: '-- synthetic fixture  ' }))
    vi.stubGlobal('fetch', fetch)
    try {
      await session.refresh()
      const original = scope.run(() => useSqlOriginal(id))!
      await original.reveal()
      expect(fetch).toHaveBeenCalledTimes(1)
      await session.refresh()
      expect(fetch).toHaveBeenCalledTimes(2)
      const pending = original.reveal()
      expect(fetch.mock.calls[2]?.[0]).toBe('/api/admin/sql-requests/req/sql')
      expect(fetch.mock.calls[2]?.[1].cache).toBe('no-store')
      id.value = 'another'
      expect(fetch.mock.calls[2]?.[1].signal.aborted).toBe(true)
      delayed(Response.json({ sql: '-- stale fixture' }))
      await pending
      expect(original.text.value).toBeNull()
      await original.reveal()
      expect(original.text.value).toBe('-- synthetic fixture  ')
      id.value = undefined
      expect(original.text.value).toBeNull()
    } finally {
      scope.stop()
    }
  })

  it('审计员只有在打开详情时才发起请求；关闭会清空并取消旧请求', async () => {
    const scope = effectScope()
    let delayed: (response: Response) => void = () => {}
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json(auth))
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            delayed = resolve
          }),
      )
      .mockResolvedValueOnce(Response.json({ ...auditSummary, ...detailFields }))
    vi.stubGlobal('fetch', fetch)
    await session.refresh()
    try {
      const record = scope.run(() => useRecordDetail('permission-changes'))!
      expect(fetch).toHaveBeenCalledTimes(1)
      record.open(41)
      expect(fetch.mock.calls[1]?.[0]).toBe('/api/admin/permission-changes/41')
      record.close()
      expect(fetch.mock.calls[1]?.[1].signal.aborted).toBe(true)
      delayed(Response.json({ ...auditSummary, id: 41, ...detailFields }))
      expect(record.item.value).toBeNull()
      record.open(42)
      await vi.waitFor(() => expect(record.item.value?.id).toBe(42))
      expect(new Headers(fetch.mock.calls[2]?.[1].headers).has('X-CSRF-Token')).toBe(false)
      expect(record.item.value?.details).toEqual(detailFields.details)
      record.close()
      expect(record.item.value).toBeNull()
    } finally {
      scope.stop()
    }
  })
})
