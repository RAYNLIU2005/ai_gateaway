// @vitest-environment jsdom

import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import GrantedSubjectObjects from '@/features/authorization/components/GrantedSubjectObjects.vue'
import type { GrantedSubjectObject } from '@/lib/contracts'

vi.mock('@/lib/session', async () => {
  const { ref } = await import('vue')
  return {
    session: {
      identity: ref({ id: 'owner', role: 'owner' }),
      read: (operation: () => Promise<unknown>) => operation(),
    },
    may: () => true,
  }
})

const subject = {
  subject_type: 'group',
  subject_id: 'oc_fixture',
  name: 'Fixture',
  created_at: null,
  updated_at: null,
} as const

const grants: GrantedSubjectObject[] = Array.from({ length: 21 }, (_, index) => ({
  id: `grant-${index}`,
  subject_type: subject.subject_type,
  subject_id: subject.subject_id,
  schema: 'pilot',
  object_name: index === 20 ? 'orders' : `fixture_${index}`,
  kind: 'table',
  manual_source: true,
  regex_rule_ids: [],
  approval_id: null,
  updated_at: null,
  revoked_at: null,
  created_at: '',
}))

afterEach(() => vi.unstubAllGlobals())

it('searches across pages, resets pagination and selection, and clears the search', async () => {
  const fetch = vi.fn(async (path: string) => {
    const { searchParams } = new URL(path, 'http://localhost')
    const term = searchParams.get('search')?.toLowerCase() ?? ''
    const matching = grants.filter((row) => `${row.schema}.${row.object_name}`.includes(term))
    const limit = Number(searchParams.get('limit'))
    const offset = Number(searchParams.get('offset'))
    return Response.json({
      items: matching.slice(offset, offset + limit),
      total: matching.length,
      limit,
      offset,
    })
  })
  vi.stubGlobal('fetch', fetch)
  const wrapper = mount(GrantedSubjectObjects, {
    props: { subject },
    global: {
      stubs: {
        RouterLink: { template: '<a><slot /></a>' },
        RecordSheet: { template: '<div><slot /></div>' },
        ActionDialog: true,
      },
    },
  })
  const button = (text: string) => wrapper.findAll('button').find((item) => item.text() === text)!
  const input = wrapper.get('input[type="search"]')
  const form = wrapper.get('form[role="search"]')
  try {
    await flushPromises()
    const pageSize = wrapper.get('select')
    expect(pageSize.element.value).toBe('20')
    expect(Array.from(pageSize.element.options, ({ value }) => value)).toEqual(['20', '50', '100'])
    expect(wrapper.text()).not.toContain('orders')
    await input.setValue('  PILOT.orders  ')
    await form.trigger('submit')
    await flushPromises()
    const path = '/api/admin/feishu-subjects/group/oc_fixture/object-grants'
    expect(fetch.mock.lastCall?.[0]).toBe(`${path}?limit=20&offset=0&search=PILOT.orders`)
    expect(wrapper.text()).toContain('orders')
    expect(wrapper.text()).toContain('共 1 条')

    await button('清除搜索').trigger('click')
    await flushPromises()
    expect(input.element).toHaveProperty('value', '')
    expect(fetch.mock.lastCall?.[0]).toBe(`${path}?limit=20&offset=0`)
    await button('下一页').trigger('click')
    await flushPromises()
    expect(fetch.mock.lastCall?.[0]).toBe(`${path}?limit=20&offset=20`)
    await wrapper.get('[aria-label="全选本页授权"]').trigger('click')
    expect(button('批量移除（1）').element).toHaveProperty('disabled', false)

    await pageSize.setValue('50')
    await flushPromises()
    expect(fetch.mock.lastCall?.[0]).toBe(`${path}?limit=50&offset=0`)
    expect(wrapper.findAll('tbody tr')).toHaveLength(grants.length)
    expect(button('批量移除（0）').element).toHaveProperty('disabled', true)

    await input.setValue('not_found')
    await form.trigger('submit')
    await flushPromises()
    expect(fetch.mock.lastCall?.[0]).toBe(`${path}?limit=50&offset=0&search=not_found`)
    expect(wrapper.text()).toContain('没有匹配的已授权对象')

    await pageSize.setValue('100')
    await flushPromises()
    expect(fetch.mock.lastCall?.[0]).toBe(`${path}?limit=100&offset=0&search=not_found`)

    await wrapper.setProps({ subject: { ...subject, subject_id: 'oc_another' } })
    await flushPromises()
    expect(input.element).toHaveProperty('value', '')
    expect(fetch.mock.lastCall?.[0]).toBe(
      `${path.replace('oc_fixture', 'oc_another')}?limit=100&offset=0`,
    )
  } finally {
    wrapper.unmount()
  }
})
