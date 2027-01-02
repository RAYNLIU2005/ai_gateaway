import { afterEach, describe, expect, it, vi } from 'vitest'
import { executeSqlTest, executionTokenError } from '@/features/execution/sql-execution'

const token = 'qgw_' + 'z'.repeat(43)
const requestId = 'c'.repeat(32)
const body = {
  sql: 'SELECT id FROM example.orders WHERE id >= $1',
  parameters: [2],
  feishu_context: {
    chat_type: 'group' as const,
    chat_id: 'oc_fixture_chat',
    sender_open_id: 'ou_fixture_sender',
    app_id: 'cli_fixture_app',
    message_id: 'om_fixture_message',
  },
}
const result = {
  request_id: requestId,
  columns: ['id'],
  rows: [[2]],
  row_count: 1,
  truncated: false,
}

afterEach(() => vi.unstubAllGlobals())

describe('现有 SQL 执行接口', () => {
  it('向原接口 POST 完整报文，令牌只在请求头，不发送管理会话', async () => {
    const mockFetch = vi.fn<typeof fetch>().mockResolvedValue(Response.json(result))
    vi.stubGlobal('fetch', mockFetch)
    const signal = new AbortController().signal
    expect(await executeSqlTest(body, token, signal)).toEqual(result)
    expect(mockFetch).toHaveBeenCalledOnce()
    const [path, options] = mockFetch.mock.calls[0]!
    expect(path).toBe('/api/sql-executions')
    expect(options).toMatchObject({
      method: 'POST',
      body: JSON.stringify(body),
      credentials: 'omit',
      mode: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
      signal,
    })
    const headers = new Headers(options?.headers)
    expect(headers.get('authorization')).toBe(`Bearer ${token}`)
    expect(headers.get('content-type')).toBe('application/json')
    expect(headers.has('x-csrf-token')).toBe(false)
  })

  it('拒绝缺失、错误格式或非安全上下文的令牌请求', async () => {
    const mockFetch = vi.fn()
    vi.stubGlobal('fetch', mockFetch)
    expect(executionTokenError('')).toEqual(expect.any(String))
    expect(executionTokenError(`${token}\nBearer x`)).toEqual(expect.any(String))
    expect(executionTokenError(token)).toBeUndefined()
    await expect(executeSqlTest(body, 'fake')).rejects.toMatchObject({
      code: 'INVALID_TOKEN_FORMAT',
    })
    vi.stubGlobal('isSecureContext', false)
    await expect(executeSqlTest(body, token)).rejects.toMatchObject({ code: 'INSECURE_ORIGIN' })
    expect(mockFetch).not.toHaveBeenCalled()
  })

  it('保留执行接口的错误码和请求 ID，不将错误当作管理登录失败', async () => {
    const mockFetch = vi
      .fn()
      .mockResolvedValue(
        Response.json(
          { error: { code: 'invalid_execution_token', request_id: requestId } },
          { status: 401 },
        ),
      )
    vi.stubGlobal('fetch', mockFetch)
    await expect(executeSqlTest(body, token)).rejects.toMatchObject({
      code: 'invalid_execution_token',
      requestId,
    })
    expect(mockFetch).toHaveBeenCalledOnce()
  })

  it('显示 503 响应中的服务端详情和 HTTP 状态', async () => {
    const mockFetch = vi.fn().mockResolvedValue(
      Response.json(
        {
          error: {
            code: 'execution_unavailable',
            message: '业务数据库连接池暂时不可用',
            request_id: requestId,
          },
        },
        { status: 503 },
      ),
    )
    vi.stubGlobal('fetch', mockFetch)
    await expect(executeSqlTest(body, token)).rejects.toMatchObject({
      code: 'execution_unavailable',
      detail: '业务数据库连接池暂时不可用',
      status: 503,
      requestId,
    })
  })

  it('响应损坏时使用头部请求 ID 且不重试', async () => {
    const mockFetch = vi
      .fn()
      .mockResolvedValue(
        Response.json(
          { ...result, rows: ['not a row'] },
          { headers: { 'X-Request-ID': requestId } },
        ),
      )
    vi.stubGlobal('fetch', mockFetch)
    await expect(executeSqlTest(body, token)).rejects.toMatchObject({
      code: 'INVALID_EXECUTION_RESPONSE',
      requestId,
    })
    expect(mockFetch).toHaveBeenCalledOnce()
  })
})
