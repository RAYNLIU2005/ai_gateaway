import { expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import RegexGrantTable from '@/features/authorization/components/RegexGrantTable.vue'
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

it('显示所有者直接保存但尚未同步的表达式', async () => {
  const rule: RegexGrantRule = {
    id: 'pending-direct',
    schema: 'reporting',
    app_id: null,
    active_pattern: null,
    active_generation: null,
    requested_pattern: null,
    approved_pattern: '^sales_2026_[0-9]{2}$',
    oa_status: null,
    oa_error: null,
    oa_instance_code: null,
    last_sync_at: null,
    last_sync_error: null,
    schema_allowed: true,
    catalog_status: 'failed',
  }
  const html = await renderToString(
    createSSRApp({ render: () => h(RegexGrantTable, { rules: [rule] }) }),
  )
  expect(html).toContain('待同步：')
  expect(html).toContain('^sales_2026_[0-9]{2}$')
})
