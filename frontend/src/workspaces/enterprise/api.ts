import type { View, Session, Entry, Workspace, DirectorySummary } from './contracts'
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
