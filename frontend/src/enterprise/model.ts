export type Entry = {
  id: string
  channel: 'mcp' | 'feishu' | 'unknown'
  query_id?: string
  actor_name?: string
  actor?: string
  employee?: string
  client: string
  tool?: string
  created_at: string
  status: string
  elapsed_ms: number | null
  error_code?: string
  objects?: string[]
  row_count?: number
  truncated?: boolean
  trace_id?: string
  instance?: string
  subject?: string
  sender?: string
  reason?: string
  category?: string
  chat_type?: string
}
export interface Employee {
  id: string
  display_name: string
  account: string
  department: string
  enabled: boolean
  directory_active: boolean
  version: number
  mapped?: boolean
}
export interface CatalogItem {
  schema: string
  object_name: string
  generation?: string
  discoverable: boolean
  kind: string
}
export type Grant = CatalogItem & { id: string; employee: string; application?: string }
export type Application = CatalogItem & {
  id: string
  employee: string
  reason: string
  state: string
  oa_id?: string
  error_code?: string
  created_at: string
}
export interface Device {
  id: string
  client: string
  expires_at: string
  revoked_at?: string
  issued_at: string
  compensated_at?: string
}
export interface Service {
  enabled: boolean
  tools: string[]
  version: number
  available_tools: string[]
  address: string | null
}
export type DirectorySummary = {
  subjects: { id: string; name: string; kind: string; objects: number }[]
  apps: { id: string; name: string; category: string; enabled: boolean; capabilities: string[] }[]
  categories: { name: string }[]
  admins: { username: string; role: string; enabled: boolean }[]
  audit: {
    id: string
    created_at: string
    actor: string
    action: string
    resource: string
    permission: boolean
    request_id?: string
  }[]
  permissions: {
    id: string
    subject_id: string
    schema: string
    object_name: string
    origin?: string
    approval_id?: string
    revoked_at?: string
  }[]
  approvals: {
    id: string
    subject_id: string
    objects: CatalogItem[]
    status: string
    source?: string
  }[]
  settings?: { excluded: string; prefix: string; extra: string }
  stamp?: string
}
export interface Workspace {
  navigation?: DirectorySummary
  users: Employee[]
  objects: CatalogItem[]
  catalog?: CatalogItem[]
  grants: Grant[]
  applications: Application[]
  clients: string[]
  service: Service
  generated_at: string
  devices?: Device[]
}
export interface Session {
  id: string
  username: string
  role: string
  csrf_token: string
}
export interface View {
  user: Session
  data: Workspace
  calls: Entry[]
  logs: Entry[]
  complete: boolean
}
export interface DemoFrame {
  finishLabel: string
  sql: {
    preview(run: boolean, n: DirectorySummary, active: DirectorySummary['permissions']): void
    successLabel: string
    app: number
    subject: number
    text: string
    result: string
    intro: string
    subjectLabel: string
    sqlLabel: string
    runLabel: string
    empty: string
  }
  settingsText: string
  login: boolean
  header: () => import('vue').VNodeChild
  reset: () => void
  authorization: (client: string) => Promise<void>
  identity: () => import('vue').VNodeChild
  frame: (name: string) => import('vue').VNodeChild
}
export class ResponseError extends Error {
  constructor(
    public status: number,
    public id: string,
    reason: string,
  ) {
    super(reason)
  }
}
export async function request<T>(
  path: string,
  method = 'GET',
  payload?: unknown,
  csrf?: string,
  signal?: AbortSignal,
): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (payload !== undefined) headers['Content-Type'] = 'application/json'
  if (csrf) headers['X-CSRF-Token'] = csrf
  const res = await fetch('/api/' + path, {
    method,
    credentials: 'same-origin',
    headers,
    body: JSON.stringify(payload),
    cache: 'no-store',
    signal,
  })
  if (!res.ok) {
    const info = await res.json().catch(() => ({}))
    throw new ResponseError(
      res.status,
      res.headers.get('X-Request-ID') || info.error?.request_id || '—',
      info.error?.message || '读取失败，请稍后重试。',
    )
  }
  return res.status === 204 ? (undefined as T) : await res.json()
}
export async function loadWorkspace(
  personal: boolean,
  signal: AbortSignal,
  authenticated: (identity: Session) => void,
): Promise<View> {
  const user = await request<Session & { name: string }>(
    personal ? 'me' : 'admin/auth/me',
    'GET',
    undefined,
    undefined,
    signal,
  )
  if (personal) {
    user.role = 'employee'
    user.username = user.name
  }
  authenticated(user)
  const data = await request<Workspace>(
    personal ? 'me/workspace' : 'admin/enterprise/overview',
    'GET',
    undefined,
    undefined,
    signal,
  )
  if (!personal)
    data.navigation = await request<DirectorySummary>(
      'admin/enterprise/navigation',
      'GET',
      undefined,
      undefined,
      signal,
    )
  let complete = true
  async function collect(path: string) {
    const items: Entry[] = []
    for (let offset = 0; ; offset += 100) {
      const result = await request<{ items: Entry[]; total: number }>(
        path + '?limit=100&offset=' + offset,
        'GET',
        undefined,
        undefined,
        signal,
      )
      items.push(...result.items)
      if (items.length >= result.total) break
      if (items.length >= 30000 || !result.items.length) {
        complete = false
        break
      }
    }
    return items
  }
  const [calls, records] = await Promise.all([
    collect(personal ? 'me/sql-requests' : 'admin/mcp-calls'),
    personal ? Promise.resolve([]) : collect('admin/enterprise/requests'),
  ])
  return {
    user,
    data,
    calls: calls.map((x) => ({ ...x, channel: 'mcp' })),
    logs: records.filter((x) => x.channel !== 'mcp'),
    complete,
  }
}
export function objectName(o: Pick<CatalogItem, 'schema' | 'object_name'>) {
  return o.schema + '.' + o.object_name
}
export const dateParts = (s: string) =>
  new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(new Date(s))
export const day = (date: string) => dateParts(date).slice(5, 10).replace('-', '/')
export const clock = (row: { created_at: string }) =>
  day(row.created_at) + ' ' + dateParts(row.created_at).slice(-8)
export const statuses = ['成功', '拒绝', '失败']
export const statusIndex = (x: Entry) =>
  x.status === 'succeeded'
    ? 0
    : x.status === 'denied'
      ? 1
      : ['failed', 'timed_out', 'cancelled'].includes(x.status)
        ? 2
        : 3
export const matches = (values: unknown[], query: string) =>
  values.join(' ').toLocaleLowerCase().includes(query.toLocaleLowerCase())
export const format = (n: number) => n.toLocaleString('en-US')
export const percent = (n: number, d: number) => (d ? ((100 * n) / d).toFixed(2) + '%' : '—')
export const recent = (rows: Entry[], end: string, days: number) => {
  const date = dateParts(end).slice(0, 10)
  const until = Date.parse(date + 'T00:00:00+08:00') + 86400000
  return rows.filter(
    (row) =>
      Date.parse(row.created_at) >= until - 86400000 * days && Date.parse(row.created_at) < until,
  )
}
