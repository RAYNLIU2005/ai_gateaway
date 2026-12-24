import type { RouteLocationRaw } from 'vue-router'
import type { AuditEventSummary, Subject } from './contracts'

type Actor = Pick<AuditEventSummary, 'actor_type' | 'actor_id' | 'actor_name'>

export function auditActorLink(row: Actor): RouteLocationRaw | undefined {
  if (!row.actor_name || !row.actor_id) return
  if (row.actor_type === 'administrator')
    return { name: 'administrators', query: { record_id: row.actor_id } }
  if (row.actor_type === 'agent')
    return { name: 'execution-tokens', query: { record_id: row.actor_id } }
}

export function permissionSubjectLink(
  row: Pick<Subject, 'subject_type' | 'subject_id' | 'subject_name'>,
): RouteLocationRaw | undefined {
  if (row.subject_name != null)
    return {
      name: 'feishu-subjects',
      query: { record_id: row.subject_id, subject_type: row.subject_type },
    }
}
