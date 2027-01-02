import type { validateSqlExecutionDraft } from './sql-test'
import { requestIdPattern } from '../../lib/validation'

type ExecutionPayload = NonNullable<ReturnType<typeof validateSqlExecutionDraft>['input']>

export interface SqlExecutionResult {
  request_id: string
  columns: string[]
  rows: unknown[][]
  row_count: number
  truncated: boolean
}

export class SqlExecutionError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly requestId?: string,
    readonly detail?: string,
    readonly status?: number,
  ) {
    super(message)
    this.name = 'SqlExecutionError'
  }
}

const failures: Record<string, string> = {
  invalid_execution_token: '执行令牌无效、已过期或已撤销。请使用有效的 Agent 执行令牌。',
  source_scope_mismatch: '飞书应用或租户与执行令牌的登记范围不匹配。',
  group_disabled: '该飞书群未登记或未启用 SQL 执行。',
  object_not_granted: '当前群或私聊用户没有查询所引用对象的授权。',
  invalid_request: '请求未通过后端格式校验。',
  unsupported_sql: 'SQL 不符合网关支持的只读查询规则。',
  query_failed: '数据库无法执行这条查询，请检查 SQL、字段和绑定参数。',
  audit_unavailable: '执行前审计不可用，查询未发送到业务库。',
  execution_unavailable: '业务数据库暂时不可用，请查看服务端详情并核对运行记录。',
  execution_timed_out: '查询超时。请先核对该请求的运行记录，不要自动重试。',
  execution_outcome_pending: '执行结果待核对。请先查看关联审计，不要重复提交。',
}

export function executionTokenError(value: string) {
  if (!value.trim()) return '请输入后台签发的 Agent 执行令牌。'
  if (!/^qgw_[A-Za-z0-9_-]{43}$/.test(value.trim())) return '请输入完整的 qgw_ 执行令牌。'
}

function requestId(value: unknown) {
  return typeof value === 'string' && requestIdPattern.test(value) ? value : undefined
}

function isExecutionResult(data: unknown): data is SqlExecutionResult {
  if (typeof data !== 'object' || data === null) return false
  const value = data as Partial<SqlExecutionResult>
  const columns = value.columns
  return Boolean(
    requestId(value.request_id) &&
    Array.isArray(columns) &&
    columns.every((column: unknown) => typeof column === 'string') &&
    Array.isArray(value.rows) &&
    value.rows.every((row: unknown) => Array.isArray(row) && row.length === columns.length) &&
    value.row_count === value.rows.length &&
    typeof value.truncated === 'boolean',
  )
}

export async function executeSqlTest(
  payload: ExecutionPayload,
  token: string,
  signal?: AbortSignal,
): Promise<SqlExecutionResult> {
  const invalidToken = executionTokenError(token)
  if (invalidToken) throw new SqlExecutionError('INVALID_TOKEN_FORMAT', invalidToken)
  if (globalThis.isSecureContext === false) {
    throw new SqlExecutionError('INSECURE_ORIGIN', '请通过 HTTPS 或本机回环地址使用执行令牌。')
  }

  let response: Response
  try {
    response = await fetch('/api/sql-executions', {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token.trim()}`,
      },
      body: JSON.stringify(payload),
      credentials: 'omit',
      mode: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
      signal,
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new SqlExecutionError('EXECUTION_CONNECTION_ERROR', '未收到执行响应，请先核对运行记录。')
  }

  const data: unknown = await response.json().catch(() => null)
  signal?.throwIfAborted()
  const headerId = requestId(response.headers.get('x-request-id'))
  if (!response.ok) {
    const failure = (
      data as { error?: { code?: unknown; message?: unknown; request_id?: unknown } } | null
    )?.error
    const code =
      typeof failure?.code === 'string' && /^[a-z][a-z0-9_]{0,63}$/.test(failure.code)
        ? failure.code
        : `HTTP_${response.status}`
    const detail =
      response.status === 503 && typeof failure?.message === 'string' && failure.message.trim()
        ? failure.message.trim()
        : undefined
    throw new SqlExecutionError(
      code,
      Object.hasOwn(failures, code)
        ? failures[code]!
        : `执行接口返回 HTTP ${response.status}，请核对运行记录。`,
      requestId(failure?.request_id) ?? headerId,
      detail,
      response.status,
    )
  }
  if (!isExecutionResult(data)) {
    throw new SqlExecutionError('INVALID_EXECUTION_RESPONSE', '执行接口响应格式不正确。', headerId)
  }
  return data
}
