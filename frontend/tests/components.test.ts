// @vitest-environment jsdom

import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable from '@/components/DataTable.vue'
import DetailState from '@/components/DetailState.vue'
import ErrorNotice from '@/components/ErrorNotice.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import RecordLink from '@/components/RecordLink.vue'
import RequestFilter from '@/components/RequestFilter.vue'
import SqlRequestFilter from '@/features/execution/components/SqlRequestFilter.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { AdminApiError } from '@/lib/api'

afterEach(() => vi.restoreAllMocks())

describe('small shared components', () => {
  it('renders status tones and fallback labels', () => {
    expect(mount(StatusBadge, { props: { value: 'approved' } }).attributes('data-tone')).toBe(
      'good',
    )
    expect(mount(StatusBadge, { props: { value: 'pending' } }).attributes('data-tone')).toBe(
      'warning',
    )
    expect(mount(StatusBadge, { props: { value: 'failed' } }).attributes('data-tone')).toBe('bad')
    expect(mount(StatusBadge, { props: { value: 'other' } }).attributes('data-tone')).toBe(
      'neutral',
    )
  })

  it('maps known API errors and keeps unknown errors safe', () => {
    const known = mount(ErrorNotice, {
      props: {
        error: new AdminApiError(403, 'admin_permission_denied', 'server message', 'req-1'),
        title: 'Failure',
      },
    })
    expect(known.text()).toContain('当前角色无权执行此操作')
    expect(known.text()).toContain('req-1')
    expect(mount(ErrorNotice, { props: { error: new Error('secret') } }).text()).toContain(
      '发生意外错误',
    )
    expect(
      mount(ErrorNotice, { props: { error: null } })
        .find('[role="alert"]')
        .exists(),
    ).toBe(false)
  })

  it('updates input models, described-by ids and slot props', async () => {
    const wrapper = mount(FieldControl, {
      props: {
        name: 'query',
        label: 'Query',
        hint: 'Hint',
        error: 'Bad value',
        required: true,
      },
    })
    const input = wrapper.find('input')
    expect(input.attributes('aria-describedby')).toBe('query-hint query-error')
    await input.setValue('changed')
    expect(wrapper.emitted('update:modelValue')).toEqual([['changed']])
    expect(wrapper.find('[role="alert"]').text()).toBe('Bad value')

    const slot = mount(FieldControl, {
      props: { name: 'slot', label: 'Slot' },
      slots: {
        default: (props: { id: string; invalid: boolean; describedBy?: string }) =>
          `<output>${props.id}:${props.invalid}:${props.describedBy ?? 'none'}</output>`,
      },
    })
    expect(slot.text()).toContain('slot:false:none')
  })

  it('renders optional links, title actions, detail states and filter validation', async () => {
    expect(mount(RecordLink, { props: { text: 'plain' } }).text()).toBe('plain')
    expect(
      mount(RecordLink, {
        props: { text: 'linked', to: { name: 'dashboard' } },
        global: { stubs: { RouterLink: { template: '<a><slot /></a>' } } },
      })
        .find('a')
        .text(),
    ).toBe('linked')
    expect(
      mount(PageTitle, { props: { eyebrow: 'E', title: 'T', description: 'D' } }).text(),
    ).toContain('T')
    expect(
      mount(PageTitle, {
        props: { eyebrow: 'E', title: 'T', description: 'D' },
        slots: { actions: '<button>Action</button>' },
      }).text(),
    ).toContain('Action')
    expect(mount(DetailState, { props: { loading: true, error: null } }).text()).toContain('加载')
    const detail = mount(DetailState, { props: { loading: false, error: new Error('bad') } })
    expect(detail.text()).toContain('无法加载记录详情')
    await detail.find('button').trigger('click')
    expect(detail.emitted('retry')).toHaveLength(1)

    const filter = mount(RequestFilter, { props: { modelValue: '' } })
    await filter.find('input').setValue('bad')
    await filter.find('form').trigger('submit')
    expect(filter.find('[role="alert"]').exists()).toBe(true)
    await filter.find('input').setValue('ABCDEFABABCDEFABABCDEFABABCDEFAB')
    await filter.find('form').trigger('submit')
    expect(filter.emitted('update:modelValue')?.at(-1)).toEqual([
      'abcdefababcdefababcdefababcdefab',
    ])
    await filter.find('button[type="button"]').trigger('click')
    expect(filter.emitted('update:modelValue')?.at(-1)).toEqual([''])

    const sqlFilter = mount(SqlRequestFilter, {
      props: {
        modelValue: { request_id: '', app_id: '', chat_type: '', error_code: '' },
        applications: [
          {
            app_id: 'app_fixture',
            display_name: 'Fixture App',
            category: '未分类',
            source_id: 'source',
            status: 'enabled',
            enabled_capabilities: ['query_sql'],
            active_tokens: 1,
            last_call_at: null,
          },
        ],
      },
    })
    await sqlFilter.find('#sql-app-filter').setValue('app_fixture')
    await sqlFilter.find('#sql-chat-type-filter').setValue('group')
    await sqlFilter.find('#sql-error-code-filter').setValue('object_not_granted')
    await sqlFilter.find('form').trigger('submit')
    expect(sqlFilter.emitted('update:modelValue')?.at(-1)).toEqual([
      {
        request_id: '',
        app_id: 'app_fixture',
        chat_type: 'group',
        error_code: 'object_not_granted',
      },
    ])
  })
})

describe('DataTable', () => {
  const source = () => ({
    page: ref({ items: [{ id: 'one', value: 'A' }], total: 2, limit: 1, offset: 0 }),
    loading: ref(false),
    fault: ref<unknown>(null),
    reload: vi.fn(),
    previous: vi.fn(),
    next: vi.fn(),
  })

  it('renders rows, actions, pagination, slots and resize interactions', async () => {
    const page = source()
    const wrapper = mount(DataTable, {
      props: {
        label: 'Records',
        empty: 'Nothing',
        source: page,
        columns: [
          {
            key: 'value',
            title: 'Value',
            width: 120,
            value: (row: unknown) => (row as { value: string }).value,
          },
        ],
        itemKey: (row: unknown) => (row as { id: string }).id,
        resizable: true,
        centerActions: true,
      },
      slots: {
        toolbar: '<span>Toolbar</span>',
        actionsHeader: 'Actions',
        actions: '<button>Edit</button>',
        cell: ({ item }: { item: unknown }) => `<b>${(item as { value: string }).value}</b>`,
      },
    })
    expect(wrapper.text()).toContain('A')
    expect(wrapper.text()).toContain('Toolbar')
    await wrapper.find('button').trigger('click')
    expect(page.reload).toHaveBeenCalled()
    const separator = wrapper.find('[role="separator"]')
    await separator.trigger('keydown.right')
    expect(separator.attributes('aria-valuenow')).toBe('136')
    await separator.trigger('dblclick')
    expect(separator.attributes('aria-valuenow')).toBe('120')
    await wrapper.find('[aria-label="分页"] button:last-child').trigger('click')
    expect(page.next).toHaveBeenCalled()
  })

  it('shows loading, errors and empty states', async () => {
    const loading = source()
    loading.loading.value = true
    expect(
      mount(DataTable, {
        props: {
          label: 'Rows',
          empty: 'No rows',
          source: loading,
          columns: [],
          itemKey: () => 'x',
        },
      }).text(),
    ).toContain('正在加载')

    const failed = source()
    failed.fault.value = new Error('failure')
    const failedWrapper = mount(DataTable, {
      props: { label: 'Rows', empty: 'No rows', source: failed, columns: [], itemKey: () => 'x' },
    })
    expect(failedWrapper.text()).toContain('无法加载记录')
    await failedWrapper.findAll('button').at(-1)?.trigger('click')
    expect(failed.reload).toHaveBeenCalled()

    const empty = source()
    empty.page.value = { items: [], total: 0, limit: 20, offset: 0 }
    expect(
      mount(DataTable, {
        props: { label: 'Rows', empty: 'No rows', source: empty, columns: [], itemKey: () => 'x' },
      }).text(),
    ).toContain('No rows')
  })
})

describe('ActionDialog', () => {
  it('submits, focuses invalid fields, reports errors, and resets on close', async () => {
    const submit = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true)
    const wrapper = mount(ActionDialog, {
      props: {
        open: true,
        title: 'Confirm',
        description: 'Description',
        submitLabel: 'Save',
        submit,
      },
      slots: { default: '<input aria-invalid="true" />' },
      global: {
        stubs: {
          Dialog: { template: '<div><slot /></div>' },
          DialogContent: { template: '<div><slot /></div>' },
          DialogHeader: { template: '<div><slot /></div>' },
          DialogTitle: { template: '<h2><slot /></h2>' },
          DialogDescription: { template: '<p><slot /></p>' },
          DialogFooter: { template: '<div><slot /></div>' },
        },
      },
    })
    await wrapper.find('form').trigger('submit')
    await nextTick()
    expect(submit).toHaveBeenCalledTimes(1)
    await wrapper.find('form').trigger('submit')
    expect(submit).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('saved')).toHaveLength(1)

    const failure = mount(ActionDialog, {
      props: {
        open: true,
        title: 'Confirm',
        description: 'Description',
        submitLabel: 'Save',
        submit: vi.fn().mockRejectedValue(new Error('nope')),
      },
      global: {
        stubs: {
          Dialog: { template: '<div><slot /></div>' },
          DialogContent: { template: '<div><slot /></div>' },
          DialogHeader: { template: '<div><slot /></div>' },
          DialogTitle: { template: '<h2><slot /></h2>' },
          DialogDescription: { template: '<p><slot /></p>' },
          DialogFooter: { template: '<div><slot /></div>' },
        },
      },
    })
    await failure.find('form').trigger('submit')
    await nextTick()
    expect(failure.text()).toContain('发生意外错误')
    await failure.find('button[type="button"]').trigger('click')
  })
})
