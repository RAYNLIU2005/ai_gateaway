import { describe, expect, it } from 'vitest'
import { actorDisplayName, registeredSubjectDisplayName } from '@/lib/display'
import { auditActorLink, permissionSubjectLink } from '@/lib/record-links'

describe('审计操作者链接', () => {
  it('按 ID 定位管理员及 Agent 使用的令牌，不使用显示名称作为查询条件', () => {
    const actor = { actor_id: 'fixture-id', actor_name: '同名账号' }
    expect(auditActorLink({ ...actor, actor_type: 'administrator' })).toEqual({
      name: 'administrators',
      query: { record_id: actor.actor_id },
    })
    expect(auditActorLink({ ...actor, actor_type: 'agent' })).toEqual({
      name: 'execution-tokens',
      query: { record_id: actor.actor_id },
    })
  })

  it('不展示未识别的原始值，也不生成无法定位的链接', () => {
    const missing = {
      actor: 'agent:old-id',
      actor_type: 'agent',
      actor_id: null,
      actor_name: null,
    } as const
    expect(actorDisplayName(missing)).toBe('名称不可用')
    expect(auditActorLink(missing)).toBeUndefined()
    const system = { ...missing, actor: 'system:feishu_oa', actor_type: 'system' } as const
    expect(actorDisplayName(system)).toBe('飞书 OA')
    expect(auditActorLink(system)).toBeUndefined()
  })
})

describe('权限记录主体链接', () => {
  it('显示登记名称并用类型区分相同 ID 的主体；未登记时不生成链接', () => {
    const base = { app_id: 'fixture-app', subject_id: 'oc_fixture' }
    const group = { ...base, subject_type: 'group', subject_name: '实际群名' } as const
    const person = { ...base, subject_type: 'person', subject_name: '实际用户名' } as const
    expect(registeredSubjectDisplayName(group)).toBe('实际群名')
    expect(registeredSubjectDisplayName(person)).toBe('实际用户名')
    expect(permissionSubjectLink(group)).toEqual({
      name: 'feishu-subjects',
      query: { subject_type: 'group', record_id: base.subject_id },
    })
    expect(permissionSubjectLink(person)).toEqual({
      name: 'feishu-subjects',
      query: { subject_type: 'person', record_id: base.subject_id },
    })
    expect(registeredSubjectDisplayName({ ...person, subject_name: base.subject_id })).toBe(
      '未登记用户名',
    )
    expect(permissionSubjectLink({ ...person, subject_name: null })).toBeUndefined()
  })
})
