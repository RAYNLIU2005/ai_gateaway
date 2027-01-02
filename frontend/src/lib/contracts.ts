import type { Role } from './access'

export type Identifier = string | number
export type SubjectType = 'group' | 'person'
export type Decision = 'approved' | 'rejected'

export interface Identity {
  id: Identifier
  username: string
  role: Role
}
export interface SessionResponse extends Identity {
  csrf_token: string
}
export interface LoginInput {
  username: string
  password: string
}
export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}
export type ApprovalView = 'all' | 'pending' | 'synced' | 'rejected' | 'sync_error'
export interface PageQuery {
  limit: number
  offset: number
  request_id?: string
  record_id?: string
  token_app_id?: string
  pending?: boolean
  approval_view?: ApprovalView
  catalog_search?: string
  catalog_schema?: string
  catalog_kind?: CatalogObject['kind']
  grant_subject?: GrantSubject
  grant_catalog?: GrantCatalogFilter
  grant_search?: string
  subject_type?: SubjectType
  subject_search?: string
  permission_filter?: PermissionFilter
  sql_request_filter?: SqlRequestFilter
  object_grants?: ObjectGrantFilter
  history_object?: ObjectRef
}
interface UpdatedRecord {
  updated_at: string | null
}
export interface Administrator extends Identity, UpdatedRecord {
  enabled: boolean
  created_at: string
  last_login_at: string | null
}
export type CreateAdministrator = Pick<Administrator, 'username' | 'role'>
export type UpdateAdministrator = Partial<Pick<Administrator, 'role' | 'enabled'>>
export const appStatuses = {
  pending: '未启用查询能力',
  enabled: '已启用',
  disabled: '已停用',
  revoked: '已撤销',
} as const
export const appCapabilities = {
  list_tables: '列出授权对象',
  query_sql: '只读 SQL',
  metadata_read: '读取对象元数据',
} as const
export type AppStatus = keyof typeof appStatuses
export type AppCapability = keyof typeof appCapabilities
export interface GatewayApp {
  app_id: string
  display_name: string
  category: string
  source_id: string
  status: AppStatus
  enabled_capabilities: AppCapability[]
  app_secret_configured?: boolean
  active_tokens: number
  last_call_at: string | null
}
export type GatewayAppCreate = Pick<GatewayApp, 'app_id' | 'display_name'> & {
  category: string
  app_secret: string
  enabled_capabilities: AppCapability[]
}
export interface GatewayAppCreated extends GatewayApp {
  initial_token?: IssuedToken | null
}
export type GatewayAppUpdate = Pick<
  GatewayApp,
  'display_name' | 'category' | 'status' | 'enabled_capabilities'
> & { app_secret?: string }
export interface GatewayAppPermissions {
  scopes: { scope_name: string; grant_status: 1 | 2; scope_type: string | null }[]
}
export interface AppCategory {
  name: string
  app_count: number
  created_at: string
  updated_at: string | null
}
export interface ExecutionToken extends UpdatedRecord {
  last_call_at?: string | null
  app_status?: AppStatus | null
  id: Identifier
  name: string
  app_id: string
  expires_at: string
  revoked_at: string | null
  created_at: string
}
export interface TokenOptions {
  name: string
  expires_in_days: number
}
export interface IssuedToken extends ExecutionToken {
  token: string
}
export interface CreateFeishuSubject {
  subject_type: SubjectType
  subject_id: string
  name: string
}
export interface FeishuSubject extends CreateFeishuSubject, UpdatedRecord {
  active_objects?: number
  grant_sources?: number | null
  last_request_at?: string | null
  created_at: string | null
}
export interface SharedPersonalBinding {
  union_id: string
  app_id: string
  open_id: string
  status: 'enabled' | 'disabled'
  verified_at: string
}
export interface SharedPersonalAccess {
  items: SharedPersonalBinding[]
}
export type UpdateFeishuSubject = Pick<CreateFeishuSubject, 'name'>
export interface ObjectRef {
  schema: string
  object_name: string
}
export interface RegistryObject extends ObjectRef {
  kind: string
}
export interface CatalogObject extends RegistryObject {
  kind: 'table' | 'partitioned_table' | 'view' | 'materialized_view' | 'foreign_table'
  registered: boolean
  discovered: boolean
  usage_count: number
  granted?: boolean
  direct_grant_state?: 'registered' | 'review_required' | 'unsupported'
}
export interface CatalogSettingsUpdate {
  excluded_schemas: string[]
  excluded_prefixes: string[]
}
export interface CatalogSettings extends CatalogSettingsUpdate, UpdatedRecord {}
export interface CatalogSync extends UpdatedRecord {
  status: 'pending' | 'ok' | 'failed'
  last_attempt_at: string | null
  last_success_at: string | null
}
export interface ObjectGrantFilter extends ObjectRef {
  subject_type?: SubjectType
  include_inactive?: boolean
}
export type PermissionStatus = 'active' | 'revoked'
export type PermissionSource = 'direct' | 'approval' | 'regex'
export interface PermissionFilter {
  subject_type?: SubjectType
  subject_search?: string
  status?: PermissionStatus
  source?: PermissionSource
}
export interface SqlRequestFilter {
  status?: string
  started_at?: string
  ended_at?: string
  object_ref?: string
  subject_key?: string
  sender_key?: string
  category?: string

  app_id?: string
  chat_type?: 'group' | 'p2p'
  error_code?: string
}
export interface Subject {
  subject_type: SubjectType
  app_id: string
  subject_id: string
  subject_name?: string | null
}
export interface Permission extends Omit<Subject, 'app_id'>, ObjectRef, UpdatedRecord {
  id: Identifier
  approval_id: Identifier | null
  manual_source: boolean
  regex_rule_ids: string[]
  created_at: string
  revoked_at: string | null
}
export interface CatalogGrant extends Permission {
  subject_name: string
  status: 'effective' | 'revoked' | 'object_unregistered'
}
export type GrantSubject = Pick<FeishuSubject, 'subject_type' | 'subject_id'>
export type CatalogGrantStatus = 'all' | 'granted' | 'ungranted'
export interface GrantCatalogFilter {
  grant_status: CatalogGrantStatus
}
export interface GrantedSubjectObject extends Permission {
  kind: 'table' | 'view'
}
export interface DirectGrantInput {
  objects: ObjectRef[]
  confirm_catalog_review?: boolean
}
export interface DirectGrantResult {
  created: number
  existing: number
  audit_event_id?: string
}
export interface Application extends Pick<Subject, 'subject_type' | 'subject_id' | 'app_id'> {
  objects: ObjectRef[]
  reason: string
}
export type OAStatus =
  'queued' | 'pending' | 'approved' | 'rejected' | 'canceled' | 'deleted' | 'blocked'
export interface ApprovalSummary extends Subject, UpdatedRecord {
  id: Identifier
  status: string
  requested_by: Identifier | null
  requested_by_name?: string | null
  oa_status: OAStatus | null
  created_at: string
  decided_at: string | null
}
export interface Approval extends ApprovalSummary, Application {
  oa_applicant_open_id: string | null
  oa_instance_code: string | null
  oa_error: string | null
  decided_by: Identifier | null
  decision_reason: string | null
}
export interface ApprovalDecision {
  decision: Decision
  reason: string
}
export interface SqlRequestSummary extends UpdatedRecord {
  subject_name?: string | null
  subject_key?: string | null
  sender_name?: string | null
  request_id: string
  agent_name: string | null
  app_id: string | null
  app_name: string | null
  chat_type: string | null
  status: string
  error_code: string | null
  row_count: number | null
  elapsed_ms: number | null
  created_at: string
}
export interface SqlRequest extends SqlRequestSummary {
  referenced_objects?: string[]
  identity_source?: string
  sender_union_id?: string | null
  column_count: number | null
  truncated: boolean | null
  chat_id: string | null
  sender_open_id: string | null
  message_id: string | null
  source_id: string | null
  sql_fingerprint: string | null
}
export interface AuditEventSummary {
  id: Identifier
  request_id: string | null
  actor: string
  actor_type: 'administrator' | 'agent' | 'system' | 'deployment' | 'anonymous' | 'unknown'
  actor_name: string | null
  actor_id: string | null
  action: string
  resource: unknown
  created_at: string
}
export interface AuditEvent extends AuditEventSummary {
  details: unknown
}
export interface Collections {
  administrators: Administrator
  'execution-tokens': ExecutionToken
  'gateway-apps': GatewayApp
  'app-categories': AppCategory
  'feishu-subjects': FeishuSubject
  objects: RegistryObject
  'object-catalog': CatalogObject
  'subject-object-catalog': CatalogObject
  'subject-object-grants': GrantedSubjectObject
  'object-catalog/grants': CatalogGrant
  permissions: Permission
  approvals: ApprovalSummary
  'regex-approvals': RegexApprovalSummary
  'regex-grant-rules': RegexGrantRule &
    Pick<Subject, 'subject_type' | 'subject_id' | 'subject_name'>
  'sql-requests': SqlRequestSummary
  'audit-events': AuditEventSummary
  'permission-changes': AuditEventSummary
}
export type Collection = keyof Collections
export type CollectionPage<K extends Collection> = Page<Collections[K]> &
  (K extends 'object-catalog' | 'subject-object-catalog' ? { sync: CatalogSync } : unknown)
export interface Details {
  'gateway-apps': GatewayApp
  'shared-personal-access': SharedPersonalAccess
  approvals: Approval
  'regex-approvals': RegexApprovalRecord
  'sql-requests': SqlRequest
  'audit-events': AuditEvent
  'permission-changes': AuditEvent
}
export type DetailCollection = keyof Details

export type DashboardRange = 'today' | 'yesterday' | 'last_3_days' | 'last_7_days' | 'last_30_days'

export interface Dashboard {
  start?: string
  end?: string
  median_ms?: number | null
  p95_ms?: number | null
  usage?: {
    dimension: 'app' | 'group' | 'person' | 'sender'
    key: string
    label: string | null
    total: number
  }[]

  timezone: string
  granularity: 'hour' | 'day'
  counts: {
    total: number
    succeeded: number
    failed: number
    denied: number
    executing: number
    timed_out: number
    cancelled: number
  }
  pending_approvals: number
  trend: { start: string; total: number }[]
  categories?: {
    category: string
    total: number
    succeeded: number
    failed: number
    denied: number
    executing: number
    timed_out: number
    cancelled: number
  }[]
  objects: { schema: string; object_name: string; request_count: number }[]
}

export interface RegexGrantOptions {
  app_id: string | null
  apps: string[]
  schemas: string[]
}
export interface RegexGrantDraft {
  schema: string
  pattern: string
}
export interface RegexGrantPreview {
  object_name: string
  kind: 'table' | 'view'
  state: 'effective' | 'will_grant'
  previously_revoked: boolean
}
export type RegexOAStatus = Exclude<OAStatus, 'queued'>
export interface RegexGrantRule {
  id: string
  app_id: string | null
  schema: string
  active_pattern: string | null
  active_generation: number | null
  approved_pattern: string | null
  requested_pattern: string | null
  oa_status: RegexOAStatus | null
  oa_error: string | null
  oa_instance_code: string | null
  last_sync_at: string | null
  last_sync_error: string | null
  schema_allowed: boolean
  catalog_status: CatalogSync['status']
}
export interface RegexGrantRequest {
  id: string
  generation: number
  pattern: string
  operation: 'set_pattern' | 'restore'
  object_name: string | null
  status: RegexOAStatus
  oa_instance_code: string | null
  oa_error: string | null
  created_at: string
  decided_at: string | null
}

export interface RegexApprovalInput extends GrantSubject, RegexGrantDraft {
  app_id: string
  reason: string
}

export interface RegexApprovalSummary
  extends Omit<RegexGrantRequest, 'status'>, Subject, RegexGrantDraft {
  app_id: string
  rule_id: string
  status: RegexOAStatus
  requested_by: Identifier | null
  requested_by_name?: string | null
}

export interface RegexApprovalRecord extends RegexApprovalSummary {
  oa_applicant_open_id: string
  reason: string | null
}

export interface GroupParticipant {
  app_id: string
  chat_id: string
  open_id: string
  union_id: string | null
  name: string | null
  first_seen_at: string
  last_seen_at: string
}
