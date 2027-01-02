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
