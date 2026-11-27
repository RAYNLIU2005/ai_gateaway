import type { SqlRequest } from './contracts'
import { requiredFields, scopeErrors, type FieldErrors } from './validation'

type Parameter = string | number | boolean | null

type SqlTestInput = { sql: string; parameters: Parameter[] }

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

// Mirror the required identifiers in ExecutionCreate and FeishuContext.
export const sqlExecutionIdentifiers = [
  ['data_source_id', '数据源 ID'],
  ['chat_id', '飞书会话 ID'],
  ['sender_open_id', '发起用户 Open ID'],
  ['app_id', '飞书应用 ID'],
  ['tenant_key', '飞书租户标识'],
  ['message_id', '飞书消息 ID'],
] as const

type IdentityKey = (typeof sqlExecutionIdentifiers)[number][0]
export type SqlExecutionDraftFields = Record<IdentityKey | 'chat_type', string>

export function validateSqlExecutionDraft(
  sql: string,
  parameterText: string,
  fields: SqlExecutionDraftFields,
) {
  const query = validateSqlTestInput(sql, parameterText)
  const errors = {
    ...query.errors,
    ...scopeErrors(
      Object.fromEntries(
        sqlExecutionIdentifiers.map(([key, label]) => [key, [fields[key], label]]),
      ),
    ),
  }
  const { chat_type } = fields
  if (chat_type !== 'group' && chat_type !== 'p2p') {
    errors.chat_type = '请选择群聊或私聊。'
    return { errors, input: null }
  }
  if (!query.input || Object.keys(errors).length) return { errors, input: null }
  return {
    errors,
    input: {
      data_source_id: fields.data_source_id.trim(),
      ...query.input,
      feishu_context: {
        chat_type,
        chat_id: fields.chat_id.trim(),
        sender_open_id: fields.sender_open_id.trim(),
        app_id: fields.app_id.trim(),
        tenant_key: fields.tenant_key.trim(),
        message_id: fields.message_id.trim(),
      },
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
