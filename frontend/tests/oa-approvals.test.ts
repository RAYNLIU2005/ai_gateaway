import { afterEach, expect, it, vi } from 'vitest'
import { adminApi, detail, list } from '@/lib/api'
import {
  approvalOperatorName,
  approvalSourceLabel,
  oaStatusLabel,
  subjectName,
} from '@/lib/display'

const summary = {
  id: 'approval-fixture',
  subject_type: 'group',
  app_id: 'app-fixture',
  subject_id: 'chat-fixture',
  subject_name: '试点群',
  status: 'pending',
  requested_by: null,
  requested_by_name: null,
  oa_status: 'queued',
  created_at: '2026-01-01T00:00:00Z',
  decided_at: null,
}

afterEach(() => vi.unstubAllGlobals())

it('显示 OA 进度，但审批列表不会保留飞书申请人和实例详情', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(
      Response.json({
        items: [{ ...summary, oa_applicant_open_id: 'fixture', oa_instance_code: 'fixture' }],
        total: 1,
        limit: 20,
        offset: 0,
      }),
    ),
  )
  const page = await list('approvals', { limit: 20, offset: 0 })
  expect(page.items).toEqual([summary])
  expect(oaStatusLabel('queued')).toBe('等待提单')
  expect(oaStatusLabel('blocked')).toBe('已通过，未授权')
})

it('区分后台 OA、Agent OA 和历史本地审批', () => {
  expect(approvalSourceLabel({ requested_by: 'admin-fixture', oa_status: 'queued' })).toBe(
    '管理后台 / 飞书 OA',
  )
  expect(approvalSourceLabel({ requested_by: null, oa_status: 'queued' })).toBe('Agent / 飞书 OA')
  expect(approvalSourceLabel({ requested_by: 'admin-fixture', oa_status: null })).toBe(
    '历史本地审批',
  )
})

it('正则申请使用独立 OA 入口，列表不保留代提人和理由', async () => {
  const payload = {
    subject_type: 'group' as const,
    subject_id: 'oc_fixture',
    app_id: 'cli_fixture',
    schema: 'reporting',
    pattern: '^sales_[0-9]{2}$',
    reason: 'fixture reason',
  }
  const row = {
    id: 'fixture-rule-approval',
    ...payload,
    subject_name: '试点群',
    requested_by: 'admin-fixture',
    requested_by_name: 'fixture-owner',
    oa_applicant_open_id: 'fixture-person',
  }
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json(row))
    .mockResolvedValueOnce(Response.json({ items: [row], limit: 20, offset: 0, total: 1 }))
    .mockResolvedValueOnce(Response.json(row))
  vi.stubGlobal('fetch', fetch)
  await adminApi.applyRegex(payload, 'fixture-csrf')
  expect(fetch.mock.calls[0]?.[0]).toBe('/api/admin/regex-approvals')
  expect(new Headers(fetch.mock.calls[0]?.[1]?.headers).get('X-CSRF-Token')).toBe('fixture-csrf')
  expect(JSON.parse(fetch.mock.calls[0]?.[1]?.body)).toEqual(payload)
  const page = await list('regex-approvals', { limit: 20, offset: 0 })
  expect(page.items[0]?.pattern).toBe(payload.pattern)
  expect(page.items[0]?.subject_name).toBe('试点群')
  expect(page.items[0]?.requested_by_name).toBe('fixture-owner')
  expect(page.items[0]).not.toHaveProperty('reason')
  expect(page.items[0]).not.toHaveProperty('oa_applicant_open_id')
  expect((await detail('regex-approvals', row.id)).reason).toBe(payload.reason)
})

it('有登记名称时显示名称，否则显示主体 ID', () => {
  expect(subjectName(summary)).toBe('试点群')
  expect(subjectName({ ...summary, subject_name: null })).toBe('chat-fixture')
  expect(subjectName({ subject_id: 'chat-fixture' })).toBe('chat-fixture')
})

it('后台操作者优先显示用户名，缺少用户名时回退 ID，Agent 无操作者', () => {
  expect(
    approvalOperatorName({ requested_by: 'admin-fixture', requested_by_name: 'fixture-owner' }),
  ).toBe('fixture-owner')
  expect(approvalOperatorName({ requested_by: 'admin-fixture' })).toBe('admin-fixture')
  expect(approvalOperatorName(summary)).toBeNull()
})
