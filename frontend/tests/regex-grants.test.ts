import { afterEach, describe, expect, it, vi } from 'vitest'
import { adminApi } from '@/lib/api'
import { grantSourceLabel, regexRuleStatus } from '@/lib/display'

const subject = { subject_type: 'group' as const, subject_id: 'oc:fixture' }
const pattern = { schema: 'reporting', pattern: '^sales_[0-9]{2}$' }

afterEach(() => vi.unstubAllGlobals())

describe('飞书正则授权', () => {
  it('按主体编码路由，以 CSRF 预览并直接保存所有者规则', async () => {
    const fetch = vi.fn().mockImplementation(() => Promise.resolve(Response.json({})))
    vi.stubGlobal('fetch', fetch)
    await adminApi.previewRegexGrants(subject, pattern, 25, 'fixture-csrf')
    await adminApi.createRegexGrantRule(
      subject,
      { ...pattern, exclude_objects: ['sales_01'] },
      'fixture-csrf',
    )
    const base = '/api/admin/feishu-subjects/group/oc%3Afixture/regex-grant-rules'
    expect(fetch.mock.calls[0]?.[0]).toBe(`${base}/preview?limit=25&offset=25`)
    expect(JSON.parse(fetch.mock.calls[0]?.[1]?.body)).toEqual(pattern)
    expect(fetch.mock.calls[1]?.[0]).toBe(base)
    expect(new Headers(fetch.mock.calls[1]?.[1]?.headers).get('X-CSRF-Token')).toBe('fixture-csrf')
    expect(JSON.parse(fetch.mock.calls[1]?.[1]?.body)).toEqual({
      ...pattern,
      exclude_objects: ['sales_01'],
    })
  })

  it('区分待同步与已生效，并显示人工和正则共同支撑的权限', () => {
    expect(
      regexRuleStatus({
        schema_allowed: true,
        approved_pattern: 'sales',
        active_pattern: null,
        oa_status: 'approved',
      }),
    ).toBe('已批待同步')
    expect(
      regexRuleStatus({
        schema_allowed: true,
        approved_pattern: null,
        active_pattern: 'sales',
        oa_status: 'pending',
      }),
    ).toBe('已生效 · 变更待批')
    expect(
      grantSourceLabel({ manual_source: true, regex_rule_ids: ['r1', 'r2'], approval_id: null }),
    ).toBe('直接授权 + 正则规则（2）')
  })
})
