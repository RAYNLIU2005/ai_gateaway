import type {
  ApprovalSummary,
  FeishuSubject,
  OAStatus,
  Permission,
  RegexGrantRule,
  Subject,
  SubjectType,
} from './contracts'

const time = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
})
export const displayTime = (value: string | null | undefined) => {
  if (!value) return '—'
  const parsed = new Date(value)
  return Number.isNaN(parsed.valueOf()) ? value : time.format(parsed)
}
export const subjectLabels: Record<SubjectType, string> = { group: '飞书群', person: '私聊用户' }
export const feishuSubjectNameLabel = (type: SubjectType) =>
  type === 'person' ? '用户名' : '群聊名称'
export function feishuSubjectDisplayName(row: FeishuSubject) {
  const name = row.name.trim()
  if (!name || name === row.subject_id || /^(?:ou|oc)_[\w-]+$/u.test(name))
    return `未登记${feishuSubjectNameLabel(row.subject_type)}`
  return name
}
export const subjectName = (row: Pick<Subject, 'subject_name' | 'subject_id'>) =>
  row.subject_name || row.subject_id
export const kindLabel = (kind: string) =>
  ({
    table: '表',
    partitioned_table: '分区表',
    foreign_table: '外部表',
    view: '视图',
    materialized_view: '物化视图',
  })[kind] ?? kind
export const statusLabels: Record<string, string> = {
  pending: '待审批',
  approved: '已批准',
  rejected: '已拒绝',
  denied: '已拒绝',
  running: '执行中',
  executing: '执行中',
  success: '成功',
  succeeded: '成功',
  failed: '失败',
  error: '失败',
  timeout: '超时',
  timed_out: '超时',
  unknown: '待核对',
  reconciliation_required: '待核对',
  pending_reconciliation: '待核对',
  enabled: '已启用',
  disabled: '已停用',
  active: '有效',
  revoked: '已撤销',
  expired: '已过期',
}
export const statusLabel = (value: string) => statusLabels[value] ?? value
const oaLabels: Record<OAStatus, string> = {
  queued: '等待提单',
  pending: '飞书待审批',
  approved: '飞书已通过',
  rejected: '飞书已拒绝',
  canceled: '飞书已撤回',
  deleted: '飞书已删除',
  blocked: '已通过，未授权',
}
export const oaStatusLabel = (value: OAStatus | null | undefined) =>
  value ? (oaLabels[value] ?? value) : '—'
export function approvalSourceLabel(row: Pick<ApprovalSummary, 'requested_by' | 'oa_status'>) {
  if (!row.oa_status) return '历史本地审批'
  return row.requested_by ? '管理后台 / 飞书 OA' : 'Agent / 飞书 OA'
}
export const approvalOperatorName = (
  row: Pick<ApprovalSummary, 'requested_by' | 'requested_by_name'>,
) => row.requested_by_name || row.requested_by
export const show = (value: unknown): string => {
  if (value == null || value === '') return '—'
  if (typeof value === 'object') return JSON.stringify(value, null, 2)
  return String(value)
}

export function grantSourceLabel(
  row: Pick<Permission, 'approval_id' | 'manual_source' | 'regex_rule_ids'>,
) {
  const sources: string[] = []
  if (row.manual_source) sources.push(row.approval_id ? '审批授权' : '直接授权')
  if (row.regex_rule_ids?.length) sources.push(`正则规则（${row.regex_rule_ids.length}）`)
  return sources.join(' + ') || '无当前来源'
}

export function regexRuleStatus(
  row: Pick<RegexGrantRule, 'schema_allowed' | 'active_pattern' | 'approved_pattern' | 'oa_status'>,
) {
  if (!row.schema_allowed) return 'Schema 不在允许名单'
  if (row.approved_pattern) {
    if (row.active_pattern) return '旧版本生效 · 新版本待同步'
    return row.oa_status === 'approved' ? '已批待同步' : '已保存待同步'
  }
  if (row.active_pattern) return row.oa_status === 'pending' ? '已生效 · 变更待批' : '已生效'
  if (row.oa_status === 'pending') return '审批中 · 未生效'
  if (row.oa_status === 'rejected' || row.oa_status === 'deleted' || row.oa_status === 'blocked')
    return oaStatusLabel(row.oa_status)
  return '未生效'
}
