import { afterEach, expect, it, vi } from 'vitest'
import { list } from '@/lib/api'
import { approvalSourceLabel, oaStatusLabel } from '@/lib/display'

const summary = {
  id: 'approval-fixture',
  subject_type: 'group',
  app_id: 'app-fixture',
  tenant_key: 'tenant-fixture',
  subject_id: 'chat-fixture',
  status: 'pending',
  requested_by: null,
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
