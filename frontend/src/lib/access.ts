export const roleLabels = {
  owner: '所有者',
  operator: '运营人员',
  approver: '审批人员',
  auditor: '审计人员',
} as const

export type Role = keyof typeof roleLabels

const abilities = {
  manageAdministrators: ['owner'],
  readParticipants: ['owner', 'auditor'],
  manageTokens: ['owner'],
  manageCatalogSettings: ['owner'],
  manageAppCategories: ['owner'],
  useSqlTestConsole: ['owner'],
  readSqlOriginal: ['owner'],
  manageFeishuSubjects: ['owner', 'operator'],
  directGrant: ['owner'],
  manageRegexGrants: ['owner'],
  applyGrant: ['owner', 'operator'],
  revokeGrant: ['owner', 'operator'],
  decideApproval: ['owner', 'approver'],
} satisfies Record<string, Role[]>

export type Ability = keyof typeof abilities

export function can(role: Role | undefined, ability: Ability): boolean {
  return role !== undefined && (abilities[ability] as readonly Role[]).includes(role)
}
