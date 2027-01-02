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

export async function request<T>(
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
