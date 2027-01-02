// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref, shallowRef } from 'vue'
import type { CatalogGrant, ObjectGrantFilter } from '@/lib/contracts'
import type { PageSource } from '@/lib/use-page'

const mocks = vi.hoisted(() => ({
  usePage:
    vi.fn<
      (
        collection: string,
        options: { objectGrants: () => ObjectGrantFilter },
      ) => PageSource<CatalogGrant>
    >(),
}))

vi.mock('@/lib/use-page', () => ({ usePage: mocks.usePage }))

import ObjectGrants from '@/features/authorization/components/ObjectGrants.vue'
import RecordSheet from '@/components/RecordSheet.vue'

afterEach(() => vi.clearAllMocks())

describe('ObjectGrants', () => {
  it('identifies grants for same-name Feishu subjects and updates grant filters', async () => {
    const object = { schema: 'pilot', object_name: 'orders' }
    const person: CatalogGrant = {
      ...object,
      id: 'person-grant',
      subject_type: 'person',
      subject_id: 'on_fixture_person',
      subject_name: '同名主体',
      manual_source: true,
      approval_id: null,
      regex_rule_ids: ['rule-1'],
      status: 'effective',
      created_at: '2026-12-24T00:00:00Z',
      updated_at: null,
      revoked_at: null,
    }
    const group: CatalogGrant = {
      ...person,
      id: 'group-grant',
      subject_type: 'group',
      subject_id: 'oc_fixture_group',
    }
    const page = shallowRef({ items: [person, group], total: 2, limit: 20, offset: 0 })
    mocks.usePage.mockReturnValue({
      page,
      loading: ref(false),
      fault: shallowRef(null),
      reload: vi.fn(),
      previous: vi.fn(),
      next: vi.fn(),
    })
    const wrapper = mount(ObjectGrants, {
      props: { object },
      global: { stubs: { RouterLink: { template: '<a><slot /></a>' } } },
    })
    const request = mocks.usePage.mock.calls[0]?.[1].objectGrants

    expect(request?.()).toEqual({
      ...object,
      subject_type: undefined,
      include_inactive: false,
    })

    const rows = wrapper.findAll('tbody tr')
    expect(rows.map((row) => row.find('td').text())).toEqual([
      expect.stringMatching(/私聊用户 · 同名主体\s*on_fixture_person/u),
      expect.stringMatching(/飞书群 · 同名主体\s*oc_fixture_group/u),
    ])
    expect(
      rows[0]
        ?.findAll('td')
        .slice(1)
        .map((cell) => cell.text()),
    ).toEqual(['直接授权 + 正则规则（1）', '有效', '—'])

    await wrapper.find('select').setValue('person')
    await wrapper.find('input[type="checkbox"]').setValue(true)
    expect(request?.()).toEqual({
      ...object,
      subject_type: 'person',
      include_inactive: true,
    })
    page.value = {
      ...page.value,
      items: [
        { ...person, id: 'revoked-grant', status: 'revoked' },
        { ...person, id: 'unregistered-grant', status: 'object_unregistered' },
      ],
    }
    await nextTick()
    expect(wrapper.text()).toContain('已撤销')
    expect(wrapper.text()).toContain('对象未登记')
  })
})

describe('RecordSheet', () => {
  const stubs = {
    Sheet: { template: '<div><slot /></div>' },
    SheetContent: { template: '<div><slot /></div>' },
    SheetDescription: { template: '<p><slot /></p>' },
    SheetHeader: { template: '<header><slot /></header>' },
    SheetTitle: { template: '<h2><slot /></h2>' },
    RecordLink: {
      props: ['text'],
      template: '<span>{{ text }}</span>',
    },
  }

  it('renders field values, links, slots and wide layout', () => {
    const wrapper = mount(RecordSheet, {
      props: {
        open: true,
        title: 'Details',
        description: 'Description',
        wide: true,
        fields: [
          { label: 'Name', value: 'Fixture' },
          { label: 'Empty', value: null },
          { label: 'JSON', value: { key: 'value' }, to: { name: 'dashboard' } },
        ],
      },
      global: { stubs },
      slots: { default: '<p>Body</p>', actions: '<button>Close</button>' },
    })
    expect(wrapper.text()).toContain('Details')
    expect(wrapper.text()).toContain('Fixture')
    expect(wrapper.text()).toContain('—')
    expect(wrapper.text()).toContain('"key": "value"')
    expect(wrapper.text()).toContain('Body')
    expect(wrapper.text()).toContain('Close')
    expect(wrapper.find('[class*="max-w-[590px]"]').exists()).toBe(true)
  })

  it('renders without optional fields', () => {
    const wrapper = mount(RecordSheet, {
      props: { open: false, title: 'Empty', description: 'No fields' },
      global: { stubs },
    })
    expect(wrapper.text()).toContain('Empty')
    expect(wrapper.find('dl').exists()).toBe(false)
  })
})
