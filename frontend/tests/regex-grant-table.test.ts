import { expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import RegexGrantTable from '@/components/RegexGrantTable.vue'
import type { RegexGrantRule } from '@/lib/contracts'

it('以表格展示生效规则、待批表达式、对账状态和操作', async () => {
  const rule: RegexGrantRule = {
    id: 'fixture',
    schema: 'reporting',
    app_id: 'cli_fixture',
    active_pattern: '^sales$',
    active_generation: 1,
    requested_pattern: '^orders$',
    approved_pattern: null,
    oa_status: 'pending',
    oa_error: null,
    oa_instance_code: null,
    last_sync_at: null,
    last_sync_error: null,
    schema_allowed: true,
    catalog_status: 'ok',
  }
  const html = await renderToString(
    createSSRApp({
      render: () => h(RegexGrantTable, { rules: [rule] }, { actions: () => h('button', '历史') }),
    }),
  )
  expect(html).toContain('<table')
  for (const label of ['Schema', '规则范围', '正则表达式', '版本', '状态', '最近对账', '操作']) {
    expect(html).toContain(label)
  }
  for (const value of [
    'reporting',
    'cli_fixture',
    '^sales$',
    '^orders$',
    '已生效 · 变更待批',
    '历史',
  ]) {
    expect(html).toContain(value)
  }
})
