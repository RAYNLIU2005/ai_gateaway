import { describe, expect, it } from 'vitest'
import { can, type Role } from '@/lib/access'
import { objectKey, parseDays, validateApplication } from '@/lib/validation'

const roles: Role[] = ['owner', 'operator', 'approver', 'auditor']

describe('角色与表单边界', () => {
  it('按角色区分操作权限，所有角色可读', () => {
    expect(roles.filter((role) => can(role, 'manageAdministrators'))).toEqual(['owner'])
    expect(roles.filter((role) => can(role, 'useSqlTestConsole'))).toEqual(['owner'])
    expect(roles.filter((role) => can(role, 'manageTokens'))).toEqual(['owner'])
    expect(roles.filter((role) => can(role, 'manageFeishuSubjects'))).toEqual(['owner', 'operator'])
    expect(roles.filter((role) => can(role, 'applyGrant'))).toEqual(['owner', 'operator'])
    expect(roles.filter((role) => can(role, 'revokeGrant'))).toEqual(['owner', 'operator'])
    expect(roles.filter((role) => can(role, 'decideApproval'))).toEqual(['owner', 'approver'])
  })

  it('拒绝无效或非整数的令牌天数', () => {
    expect(parseDays('30')).toBe(30)
    expect(parseDays('730')).toBe(730)
    for (const value of ['', '0', '-1', '1.5', '1e2', '731', '9007199254740992']) {
      expect(parseDays(value)).toBeNull()
    }
  })

  it('以完整 schema/对象名组合去重，拒绝空理由或对象', () => {
    const a = { schema: 'a.b', object_name: 'c' }
    const b = { schema: 'a', object_name: 'b.c' }
    const input = {
      subject_type: 'person' as const,
      app_id: 'app',
      subject_id: 'user',
      objects: [a, b],
      reason: '报表核对',
    }
    expect(objectKey(a)).not.toBe(objectKey(b))
    expect(validateApplication(input)).toEqual({})
    expect(validateApplication({ ...input, objects: [a, a], reason: '  ' })).toMatchObject({
      objects: expect.any(String),
      reason: expect.any(String),
    })
    expect(validateApplication({ ...input, subject_id: '', objects: [] })).toMatchObject({
      subject_id: expect.any(String),
      objects: expect.any(String),
    })
  })
})
