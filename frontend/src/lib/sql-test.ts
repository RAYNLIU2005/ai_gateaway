import type { SqlRequest } from './contracts'
import { requiredFields, type FieldErrors } from './validation'

type Parameter = string | number | boolean | null

export type SqlTestInput = { sql: string; parameters: Parameter[] }

function isParameter(value: unknown): value is Parameter {
  if (value === null || typeof value === 'boolean') return true
  if (typeof value === 'number')
    return Number.isFinite(value) && (!Number.isInteger(value) || Number.isSafeInteger(value))
  return typeof value === 'string' && !value.includes('\0') && [...value].length <= 8192
}

export function validateSqlTestInput(
  sql: string,
  parameterText: string,
): { errors: FieldErrors; input: SqlTestInput | null } {
  const errors = requiredFields({ sql: [sql, 'SQL'] })
  if (!errors.sql && [...sql].length > 16384) errors.sql = 'SQL 不能超过 16384 个字符。'
  let parsed: unknown
  try {
    parsed = JSON.parse(parameterText.trim() || '[]')
  } catch {
    errors.parameters = '请填写合法的 JSON 数组。'
    return { errors, input: null }
  }
  if (!Array.isArray(parsed) || parsed.length > 32 || !parsed.every(isParameter)) {
    errors.parameters =
      '参数须为最多 32 项的标量数组；不允许嵌套值、超长字符串或超出安全范围的整数。'
    return { errors, input: null }
  }
  return { errors, input: errors.sql ? null : { sql, parameters: parsed } }
}

export function buildSqlExecutionExample({ sql, parameters }: SqlTestInput) {
  return {
    data_source_id: 'example_source',
    sql,
    parameters,
    feishu_context: {
      chat_type: 'group',
      chat_id: 'oc_example_chat',
      sender_open_id: 'ou_example_sender',
      app_id: 'cli_example_app',
      tenant_key: 'example_tenant',
      message_id: 'om_example_message',
    },
  }
}

type AuditedSqlContext = Pick<
  SqlRequest,
  'source_id' | 'chat_type' | 'chat_id' | 'sender_open_id' | 'app_id' | 'tenant_key' | 'message_id'
>

export function readSqlExecutionContext(record: AuditedSqlContext) {
  return {
    data_source_id: record.source_id,
    feishu_context: {
      chat_type: record.chat_type,
      chat_id: record.chat_id,
      sender_open_id: record.sender_open_id,
      app_id: record.app_id,
      tenant_key: record.tenant_key,
      message_id: record.message_id,
    },
  }
}
