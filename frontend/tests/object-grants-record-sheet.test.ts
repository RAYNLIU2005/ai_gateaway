// @vitest-environment jsdom
/* eslint-disable @typescript-eslint/no-explicit-any */

import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  options: undefined as any,
  columns: undefined as any,
  source: {
    page: { value: { items: [], total: 0, limit: 20, offset: 0 } },
    loading: { value: false },
    fault: { value: null },
    reload: vi.fn(),
    previous: vi.fn(),
    next: vi.fn(),
  },
}))

const DataTableStub = {
  props: ['columns'],
  setup(props: { columns?: any[] }) {
    mocks.columns = props.columns
  },
  template: '<div />',
}

vi.mock('@/lib/use-page', () => ({
  usePage: vi.fn((_collection: string, options: any) => {
    mocks.options = options
    return mocks.source
  }),
}))

import ObjectGrants from '@/components/ObjectGrants.vue'
import RecordSheet from '@/components/RecordSheet.vue'

afterEach(() => vi.clearAllMocks())

describe('ObjectGrants', () => {
  it('updates grant filters and exposes display columns', async () => {
    const wrapper = mount(ObjectGrants, {
      props: { object: { schema: 'pilot', object_name: 'orders' } },
      global: { stubs: { DataTable: DataTableStub } },
    })

    expect(mocks.options.objectGrants()).toEqual({
      schema: 'pilot',
      object_name: 'orders',
      subject_type: undefined,
      include_inactive: false,
    })
    await wrapper.find('select').setValue('person')
    await wrapper.find('input[type="checkbox"]').setValue(true)
    expect(mocks.options.objectGrants()).toEqual({
      schema: 'pilot',
      object_name: 'orders',
      subject_type: 'person',
      include_inactive: true,
    })

    const columns = mocks.columns as any[]
    const row = {
      subject_name: 'Fixture',
      manual_source: true,
      approval_id: null,
      regex_rule_ids: ['rule-1'],
      status: 'effective',
      updated_at: null,
    }
    expect(columns[0].value(row)).toBe('Fixture')
    expect(columns[1].value(row)).toBe('直接授权 + 正则规则（1）')
    expect(columns[2].value(row)).toBe('有效')
    expect(columns[3].value(row)).toBe('—')
    expect(columns[2].value({ ...row, status: 'revoked' })).toBe('已撤销')
    expect(columns[2].value({ ...row, status: 'object_unregistered' })).toBe('对象未登记')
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
    expect(wrapper.find('.sm\\:max-w-4xl').exists()).toBe(true)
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
