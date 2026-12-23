import { afterEach, expect, it, vi } from 'vitest'
import { effectScope } from 'vue'
import { feishuSubjectDisplayName } from '@/lib/display'
import { session } from '@/lib/session'
import { useRecordDetail } from '@/lib/use-record-detail'

afterEach(() => vi.unstubAllGlobals())

it('loads only the selected personal identity, and clears an outdated response on switch', async () => {
  const scope = effectScope()
  let respond: (r: Response) => void = () => {}
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(
      Response.json({ id: '1', username: 'fixture', role: 'owner', csrf_token: 'csrf' }),
    )
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          respond = resolve
        }),
    )
    .mockResolvedValueOnce(Response.json({ items: [] }))
  vi.stubGlobal('fetch', fetch)
  try {
    await session.refresh()
    const detail = scope.run(() => useRecordDetail('shared-personal-access'))!
    expect(fetch).toHaveBeenCalledTimes(1)
    detail.open('ou_first')
    expect(fetch.mock.calls[1]?.[0]).toBe(
      '/api/admin/feishu-subjects/person/ou_first/shared-access',
    )
    detail.open('ou_second')
    expect(fetch.mock.calls[1]?.[1]?.signal.aborted).toBe(true)
    expect(fetch.mock.calls[2]?.[0]).toBe(
      '/api/admin/feishu-subjects/person/ou_second/shared-access',
    )
    respond(Response.json({ items: [{ union_id: 'stale' }] }))
    await vi.waitFor(() => expect(detail.item.value).toEqual({ items: [] }))
    detail.close()
    expect(detail.item.value).toBeNull()
  } finally {
    scope.stop()
  }
})

it('shows registered names for people and groups without treating a raw ID as a name', () => {
  const person = {
    subject_type: 'person',
    subject_id: 'ou_fixture',
    name: '刘宇',
    created_at: null,
    updated_at: null,
  } as const
  const group = {
    ...person,
    subject_type: 'group',
    subject_id: 'oc_fixture',
    name: '数据测试群',
  } as const
  expect(feishuSubjectDisplayName(person)).toBe('刘宇')
  expect(feishuSubjectDisplayName(group)).toBe('数据测试群')
  expect(feishuSubjectDisplayName({ ...person, name: person.subject_id })).toBe('未登记用户名')
  expect(feishuSubjectDisplayName({ ...group, name: group.subject_id })).toBe('未登记群聊名称')
})
