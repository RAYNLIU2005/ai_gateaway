import { describe, expect, it } from 'vitest'
import {
  buildSqlExecutionExample,
  readSqlExecutionContext,
  validateSqlTestInput,
} from '@/lib/sql-test'

const sql = 'SELECT id FROM example.orders WHERE id >= $1 ORDER BY id'

describe('Agent 测试请求草稿', () => {
  it('只生成 SQL 和参数，不生成令牌、数据源或飞书身份', () => {
    expect(validateSqlTestInput(sql, '[2, "sample", null, true, 1.5]')).toEqual({
      errors: {},
      input: { sql, parameters: [2, 'sample', null, true, 1.5] },
    })
    expect(validateSqlTestInput(sql, ' ').input?.parameters).toEqual([])
  })

  it('拒绝空 SQL、超限 SQL 和 NUL 字符', () => {
    for (const value of ['  ', 'SELECT\0 1', 'x'.repeat(16385)]) {
      expect(validateSqlTestInput(value, '[]')).toMatchObject({
        errors: { sql: expect.any(String) },
        input: null,
      })
    }
  })

  it('拒绝非标量、无效、超限或会丢失精度的参数', () => {
    for (const value of [
      '{"x":1}',
      '[[1]]',
      '[{}]',
      '[1,]',
      '[1e999]',
      '[9007199254740993]',
      JSON.stringify(['\0']),
      JSON.stringify(['x'.repeat(8193)]),
      JSON.stringify(Array(33).fill(1)),
    ]) {
      expect(validateSqlTestInput(sql, value)).toMatchObject({
        errors: { parameters: expect.any(String) },
        input: null,
      })
    }
  })
})

describe('现有执行接口的飞书参数', () => {
  it('完整模板包含数据源及所有必填飞书字段，但只使用示例身份', () => {
    const input = { sql, parameters: [2] }
    const example = buildSqlExecutionExample(input)
    expect(example).toEqual({
      ...input,
      data_source_id: 'example_source',
      feishu_context: {
        chat_type: 'group',
        chat_id: 'oc_example_chat',
        sender_open_id: 'ou_example_sender',
        app_id: 'cli_example_app',
        tenant_key: 'example_tenant',
        message_id: 'om_example_message',
      },
    })
    expect(input).toEqual({ sql, parameters: [2] })
  })

  it('按原始字段查看实际运行记录，保留私聊类型和缺失的审计值', () => {
    expect(
      readSqlExecutionContext({
        source_id: 'fixture_source',
        chat_type: 'p2p',
        chat_id: 'oc_fixture_chat',
        sender_open_id: 'ou_fixture_sender',
        app_id: 'cli_fixture_app',
        tenant_key: 'fixture_tenant',
        message_id: null,
      }),
    ).toEqual({
      data_source_id: 'fixture_source',
      feishu_context: {
        chat_type: 'p2p',
        chat_id: 'oc_fixture_chat',
        sender_open_id: 'ou_fixture_sender',
        app_id: 'cli_fixture_app',
        tenant_key: 'fixture_tenant',
        message_id: null,
      },
    })
  })
})
