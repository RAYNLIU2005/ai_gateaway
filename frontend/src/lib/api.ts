import type {
  Dashboard,
  DashboardRange,
  Collections,
  Collection,
  PageQuery,
  CollectionPage,
  CatalogSettings,
  ObjectRef,
  CatalogSettingsUpdate,
  Identifier,
  DetailCollection,
  Details,
  LoginInput,
  SessionResponse,
  CreateAdministrator,
  CreateFeishuSubject,
  UpdateAdministrator,
  GatewayApp,
  GatewayAppCreate,
  GatewayAppCreated,
  GatewayAppPermissions,
  GatewayAppUpdate,
  TokenOptions,
  IssuedToken,
  FeishuSubject,
  GroupParticipant,
  DirectGrantInput,
  DirectGrantResult,
  SubjectType,
  UpdateFeishuSubject,
  Application,
  ApprovalDecision,
  GrantSubject,
  Page,
  RegexGrantDraft,
  RegexGrantOptions,
  RegexGrantRule,
  RegexGrantPreview,
  RegexGrantRequest,
  RegexApprovalInput,
  RegexApprovalRecord,
  AppCategory,
} from './contracts'

const prefix = '/api/admin'

export class AdminApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly requestId?: string,
  ) {
    super(message)
    this.name = 'AdminApiError'
  }
}

const fallbackMessages: Record<number, string> = {
  0: '无法连接管理服务。请检查网络后重试。',
  400: '请求内容无效，请检查后重试。',
  401: '会话无效或登录未通过，请重新登录。',
  403: '当前账号无权执行此操作，或会话校验未通过。',
  404: '没有找到该记录或接口。',
  409: '当前记录状态已变更或与现有记录冲突，请刷新后重试。',
  422: '提交内容未通过服务端校验，请检查表单。',
  429: '请求过于频繁，请稍后重试。',
}

function fallback(status: number) {
  return fallbackMessages[status] ?? '管理服务暂时无法完成请求，请稍后重试。'
}

export function isAuthError(error: unknown): error is AdminApiError {
  return error instanceof AdminApiError && error.status === 401
}

async function request<T>(
  path: string,
  opts: {
    method?: 'GET' | 'POST' | 'PATCH' | 'DELETE'
    body?: object
    csrf?: string
    signal?: AbortSignal
  } = {},
): Promise<T> {
  const { method = 'GET', body, csrf, signal } = opts
  const headers = new Headers({ Accept: 'application/json' })
  if (body !== undefined) headers.set('Content-Type', 'application/json')
  if (csrf !== undefined) headers.set('X-CSRF-Token', csrf)

  let response: Response
  try {
    response = await fetch(`${prefix}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
      credentials: 'same-origin',
      mode: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new AdminApiError(0, 'NETWORK_ERROR', fallback(0))
  }

  const bodyText = await response.text()
  let data: unknown
  try {
    data = bodyText ? JSON.parse(bodyText) : undefined
  } catch {
    if (response.ok)
      throw new AdminApiError(response.status, 'INVALID_RESPONSE', '管理服务返回了无法读取的响应。')
  }

  if (!response.ok) {
    const failure = (
      data as { error?: { code?: unknown; message?: unknown; request_id?: unknown } } | null
    )?.error
    throw new AdminApiError(
      response.status,
      typeof failure?.code === 'string' ? failure.code : `HTTP_${response.status}`,
      typeof failure?.message === 'string' && failure.message.trim()
        ? failure.message
        : fallback(response.status),
      typeof failure?.request_id === 'string' ? failure.request_id : undefined,
    )
  }
  return data as T
}

// Treat all record lists as summaries even if an older service returns extra detail fields.
const auditSummary = [
  'id',
  'request_id',
  'actor',
  'actor_type',
  'actor_name',
  'actor_id',
  'action',
  'resource',
  'created_at',
] as const
const summaries: { [K in Collection]?: readonly (keyof Collections[K])[] } = {
  'sql-requests': [
    'request_id',
    'agent_name',
    'app_id',
    'app_name',
    'sender_name',
    'subject_key',
    'subject_name',
    'chat_type',
    'status',
    'error_code',
    'row_count',
    'elapsed_ms',
    'created_at',
    'updated_at',
  ],
  'audit-events': auditSummary,
  'permission-changes': auditSummary,
  'regex-grant-rules': [
    'id',
    'subject_type',
    'subject_id',
    'subject_name',
    'schema',
    'active_pattern',
    'approved_pattern',
    'requested_pattern',
    'oa_status',
    'schema_allowed',
  ],
  'regex-approvals': [
    'id',
    'rule_id',
    'generation',
    'pattern',
    'operation',
    'object_name',
    'status',
    'oa_instance_code',
    'oa_error',
    'created_at',
    'decided_at',
    'subject_type',
    'subject_id',
    'subject_name',
    'schema',
    'app_id',
    'requested_by',
    'requested_by_name',
  ],
  approvals: [
    'id',
    'subject_type',
    'app_id',
    'subject_id',
    'subject_name',
    'status',
    'requested_by',
    'requested_by_name',
    'oa_status',
    'created_at',
    'decided_at',
    'updated_at',
  ],
}

export function list<K extends Collection>(
  collection: K,
  query: PageQuery,
  signal?: AbortSignal,
): Promise<CollectionPage<K>> {
  const params = new URLSearchParams({ limit: String(query.limit), offset: String(query.offset) })
  if (query.request_id) params.set('request_id', query.request_id)
  if (query.record_id) params.set('record_id', query.record_id)
  if (collection === 'audit-events') params.set('exclude_sql_execution', 'true')
  if (collection === 'permission-changes' && query.history_object) {
    params.set('schema', query.history_object.schema)
    params.set('object_name', query.history_object.object_name)
  }
  if (collection === 'object-catalog' || collection === 'subject-object-catalog') {
    if (query.catalog_search) params.set('search', query.catalog_search)
    if (query.catalog_schema) params.set('schema', query.catalog_schema)
  }
  if (collection === 'object-catalog' && query.catalog_kind) params.set('kind', query.catalog_kind)
  if (collection === 'gateway-apps' && query.catalog_search)
    params.set('search', query.catalog_search)
  if (
    collection === 'approvals' ||
    collection === 'regex-approvals' ||
    collection === 'permission-changes'
  ) {
    if (query.subject_search) params.set('subject_id', query.subject_search)
    if (query.subject_type) params.set('subject_type', query.subject_type)
    if (query.pending) params.set('pending', 'true')
  }
  if (
    (collection === 'approvals' || collection === 'regex-approvals') &&
    query.approval_view &&
    query.approval_view !== 'all'
  )
    params.set('view', query.approval_view)
  if (collection === 'feishu-subjects') {
    if (query.subject_type) params.set('subject_type', query.subject_type)
    if (query.subject_search) params.set('search', query.subject_search)
  }
  if (collection === 'permissions' && query.permission_filter) {
    const { subject_type, subject_search, status, source } = query.permission_filter
    if (subject_type) params.set('subject_type', subject_type)
    if (subject_search) params.set('subject_search', subject_search)
    if (status) params.set('status', status)
    if (source) params.set('source', source)
  }
  if (collection === 'sql-requests' && query.sql_request_filter) {
    const { app_id, chat_type, error_code } = query.sql_request_filter
    if (app_id) {
      params.set('app_id', app_id)
      params.set('exact_app', 'true')
    }
    for (const key of [
      'status',
      'started_at',
      'ended_at',
      'object_ref',
      'subject_key',
      'sender_key',
      'category',
    ] as const) {
      const value = query.sql_request_filter[key]
      if (value) params.set(key, value)
    }
    if (chat_type) params.set('chat_type', chat_type)
    if (error_code) params.set('error_code', error_code)
  }
  if (collection === 'object-catalog/grants' && query.object_grants) {
    const { schema, object_name, subject_type, include_inactive } = query.object_grants
    params.set('schema', schema)
    params.set('object_name', object_name)
    if (subject_type) params.set('subject_type', subject_type)
    if (include_inactive) params.set('include_inactive', 'true')
  }
  let path: string = collection
  if (collection === 'execution-tokens' && query.token_app_id)
    path = `gateway-apps/${part(query.token_app_id)}/tokens`
  if (collection === 'subject-object-grants' || collection === 'subject-object-catalog') {
    if (!query.grant_subject) throw new Error('A subject is required')
    const { subject_type, subject_id } = query.grant_subject
    const catalog = collection === 'subject-object-catalog'
    path = `feishu-subjects/${subject_type}/${part(subject_id)}/${catalog ? 'object-catalog' : 'object-grants'}`
    if (catalog) {
      if (!query.grant_catalog) throw new Error('A grant scope is required')
      const { grant_status } = query.grant_catalog
      params.set('grant_status', grant_status)
    } else if (query.grant_search) {
      params.set('search', query.grant_search)
    }
  }
  return request<CollectionPage<K>>(`/${path}?${params}`, { signal }).then((page) => {
    if (
      !page ||
      !Array.isArray(page.items) ||
      !Number.isSafeInteger(page.total) ||
      page.total < 0 ||
      !Number.isSafeInteger(page.limit) ||
      page.limit < 1 ||
      !Number.isSafeInteger(page.offset) ||
      page.offset < 0
    ) {
      throw new AdminApiError(200, 'INVALID_PAGE', '管理服务返回了无效的分页数据。')
    }
    const keys = summaries[collection]
    if (!keys) return page
    return {
      ...page,
      items: page.items.map((row) => {
        const summary = {} as Collections[K]
        for (const key of keys) summary[key] = row[key]
        return summary
      }),
    }
  })
}

const part = (id: Identifier) => encodeURIComponent(String(id))

export function detail<K extends DetailCollection>(
  collection: K,
  id: Identifier,
  signal?: AbortSignal,
) {
  const path =
    collection === 'shared-personal-access'
      ? `/feishu-subjects/person/${part(id)}/shared-access`
      : `/${collection}/${part(id)}`
  return request<Details[K]>(path, { signal })
}

export function mutate<T = void>(
  method: 'POST' | 'PATCH' | 'DELETE',
  path: string,
  csrf: string,
  body?: object,
  signal?: AbortSignal,
) {
  if (!csrf) throw new AdminApiError(403, 'MISSING_CSRF', '未取得会话校验令牌，请重试。')
  return request<T>(path, { method, csrf, body, signal })
}

const regexPath = ({ subject_type, subject_id }: GrantSubject, id?: string) =>
  `/feishu-subjects/${subject_type}/${part(subject_id)}/regex-grant-rules${id ? `/${part(id)}` : ''}`
const regexPage = (offset: number) => `?limit=25&offset=${offset}`

export const adminApi = {
  globalSettings: (signal: AbortSignal) =>
    request<{ options: Record<string, unknown> }>('/settings', { signal }),
  patchOptions: (options: Record<string, unknown>, csrf: string, signal: AbortSignal) =>
    mutate<{ options: Record<string, unknown> }>('PATCH', '/settings', csrf, { options }, signal),
  participants: (id: string, offset: number, signal: AbortSignal) =>
    request<Page<GroupParticipant>>(
      `/feishu-subjects/group/${part(id)}/participants?limit=25&offset=${offset}`,
      { signal },
    ),
  dashboard: (range: DashboardRange, signal?: AbortSignal) =>
    request<Dashboard>(`/dashboard?${new URLSearchParams({ range })}`, { signal }),
  sqlOriginal: (id: Identifier, signal?: AbortSignal) =>
    request<{ sql: string }>(`/sql-requests/${part(id)}/sql`, { signal }),
  me: (signal?: AbortSignal) => request<SessionResponse>('/auth/me', { signal }),
  login: (body: LoginInput, signal?: AbortSignal) =>
    request<SessionResponse>('/auth/login', { method: 'POST', body, signal }),
  logout: (csrf: string) => mutate('POST', '/auth/logout', csrf),
  catalogObject: ({ schema, object_name }: ObjectRef, signal?: AbortSignal) =>
    request<CollectionPage<'object-catalog'>>(
      `/object-catalog?${new URLSearchParams({ schema, object_name, limit: '1' })}`,
      { signal },
    ),
  catalogSettings: (signal?: AbortSignal) =>
    request<CatalogSettings>('/object-catalog/settings', { signal }),
  updateCatalogSettings: (body: CatalogSettingsUpdate, csrf: string, signal?: AbortSignal) =>
    mutate<CatalogSettings>('PATCH', '/object-catalog/settings', csrf, body, signal),
  createAdministrator: (body: CreateAdministrator, csrf: string, signal?: AbortSignal) =>
    mutate('POST', '/administrators', csrf, body, signal),
  updateAdministrator: (
    id: Identifier,
    body: UpdateAdministrator,
    csrf: string,
    signal?: AbortSignal,
  ) => mutate('PATCH', `/administrators/${part(id)}`, csrf, body, signal),
  registerApp: (body: GatewayAppCreate, csrf: string, signal?: AbortSignal) =>
    mutate<GatewayAppCreated>('POST', '/gateway-apps', csrf, body, signal),
  updateApp: (appId: string, body: GatewayAppUpdate, csrf: string, signal?: AbortSignal) =>
    mutate<GatewayApp>('PATCH', `/gateway-apps/${part(appId)}`, csrf, body, signal),
  appCategories: (limit = 100, offset = 0, signal?: AbortSignal) =>
    request<Page<AppCategory>>(`/app-categories?limit=${limit}&offset=${offset}`, { signal }),
  createAppCategory: (body: { name: string }, csrf: string, signal?: AbortSignal) =>
    mutate<AppCategory>('POST', '/app-categories', csrf, body, signal),
  renameAppCategory: (name: string, body: { name: string }, csrf: string, signal?: AbortSignal) =>
    mutate<AppCategory>('PATCH', `/app-categories/${part(name)}`, csrf, body, signal),
  deleteAppCategory: (name: string, csrf: string, signal?: AbortSignal) =>
    mutate('DELETE', `/app-categories/${part(name)}`, csrf, undefined, signal),
  checkAppPermissions: (appId: string, csrf: string, signal?: AbortSignal) =>
    mutate<GatewayAppPermissions>(
      'POST',
      `/gateway-apps/${part(appId)}/check-permissions`,
      csrf,
      {},
      signal,
    ),
  deleteApp: (appId: string, csrf: string, signal?: AbortSignal) =>
    mutate('DELETE', `/gateway-apps/${part(appId)}`, csrf, undefined, signal),
  deleteToken: (appId: string, id: Identifier, csrf: string, signal?: AbortSignal) =>
    mutate(
      'DELETE',
      `/gateway-apps/${part(appId)}/tokens/${part(id)}/record`,
      csrf,
      undefined,
      signal,
    ),
  issueToken: (appId: string, body: TokenOptions, csrf: string, signal?: AbortSignal) =>
    mutate<IssuedToken>('POST', `/gateway-apps/${part(appId)}/tokens`, csrf, body, signal),
  revokeAppToken: (appId: string, id: Identifier, csrf: string, signal?: AbortSignal) =>
    mutate('DELETE', `/gateway-apps/${part(appId)}/tokens/${part(id)}`, csrf, undefined, signal),
  revokeLegacyToken: (id: Identifier, csrf: string, signal?: AbortSignal) =>
    mutate('DELETE', `/execution-tokens/${part(id)}`, csrf, undefined, signal),
  createFeishuSubject: (body: CreateFeishuSubject, csrf: string, signal?: AbortSignal) =>
    mutate<FeishuSubject>('POST', '/feishu-subjects', csrf, body, signal),
  refreshFeishuSubjectName: (
    type: SubjectType,
    id: Identifier,
    csrf: string,
    signal?: AbortSignal,
  ) =>
    mutate<FeishuSubject>(
      'POST',
      `/feishu-subjects/${type}/${part(id)}/refresh-name`,
      csrf,
      {},
      signal,
    ),
  updateFeishuSubject: (
    type: SubjectType,
    id: string,
    body: UpdateFeishuSubject,
    csrf: string,
    signal?: AbortSignal,
  ) => mutate<FeishuSubject>('PATCH', `/feishu-subjects/${type}/${part(id)}`, csrf, body, signal),
  applyRegex: (body: RegexApprovalInput, csrf: string, signal?: AbortSignal) =>
    mutate<RegexApprovalRecord>('POST', '/regex-approvals', csrf, body, signal),
  regexGrantOptions: (signal?: AbortSignal) =>
    request<RegexGrantOptions>('/regex-grant-options', { signal }),
  regexGrantRules: (subject: GrantSubject, offset: number, signal?: AbortSignal) =>
    request<Page<RegexGrantRule>>(`${regexPath(subject)}${regexPage(offset)}`, { signal }),
  previewRegexGrants: (
    subject: GrantSubject,
    body: RegexGrantDraft & { app_id?: string },
    offset: number,
    csrf: string,
    signal?: AbortSignal,
  ) =>
    mutate<Page<RegexGrantPreview>>(
      'POST',
      `${regexPath(subject)}/preview${regexPage(offset)}`,
      csrf,
      body,
      signal,
    ),
  createRegexGrantRule: (
    subject: GrantSubject,
    body: RegexGrantDraft,
    csrf: string,
    signal?: AbortSignal,
  ) => mutate<RegexGrantRule>('POST', regexPath(subject), csrf, body, signal),
  changeRegexGrantRule: (
    subject: GrantSubject,
    id: string,
    pattern: string,
    csrf: string,
    signal?: AbortSignal,
  ) => mutate<RegexGrantRule>('PATCH', regexPath(subject, id), csrf, { pattern }, signal),
  disableRegexGrantRule: (subject: GrantSubject, id: string, csrf: string, signal?: AbortSignal) =>
    mutate<void>('DELETE', regexPath(subject, id), csrf, undefined, signal),
  regexGrantRequests: (subject: GrantSubject, id: string, offset: number, signal?: AbortSignal) =>
    request<Page<RegexGrantRequest>>(`${regexPath(subject, id)}/requests${regexPage(offset)}`, {
      signal,
    }),
  createDirectGrants: (
    type: SubjectType,
    id: string,
    body: DirectGrantInput,
    csrf: string,
    signal?: AbortSignal,
  ) =>
    mutate<DirectGrantResult>(
      'POST',
      `/feishu-subjects/${type}/${part(id)}/object-grants`,
      csrf,
      body,
      signal,
    ),
  revokeSubjectGrants: (
    type: SubjectType,
    id: Identifier,
    grantIds: Identifier[],
    csrf: string,
    signal?: AbortSignal,
  ) =>
    mutate(
      'POST',
      `/feishu-subjects/${type}/${part(id)}/object-grants/revoke`,
      csrf,
      { grant_ids: grantIds },
      signal,
    ),
  removeDirect: (id: Identifier, updated: string, csrf: string, signal?: AbortSignal) =>
    mutate(
      'DELETE',
      `/object-grants/${part(id)}/direct-source?${new URLSearchParams({ expected_update: updated })}`,
      csrf,
      undefined,
      signal,
    ),
  revokeGrant: (id: Identifier, csrf: string, signal?: AbortSignal) =>
    mutate('DELETE', `/object-grants/${part(id)}`, csrf, undefined, signal),
  apply: (body: Application, csrf: string, signal?: AbortSignal) =>
    mutate('POST', '/approvals', csrf, body, signal),
  decide: (id: Identifier, body: ApprovalDecision, csrf: string, signal?: AbortSignal) =>
    mutate('POST', `/approvals/${part(id)}/decisions`, csrf, body, signal),
}
