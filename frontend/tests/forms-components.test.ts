// @vitest-environment jsdom
/* eslint-disable @typescript-eslint/no-explicit-any */

import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => {
  return {
    api: {
      apply: vi.fn(),
      applyRegex: vi.fn(),
      previewRegexGrants: vi.fn(),
      regexGrantOptions: vi.fn(),
      createDirectGrants: vi.fn(),
      revokeGrant: vi.fn(),
      revokeSubjectGrants: vi.fn(),
      regexGrantRules: vi.fn(),
      regexGrantExclusions: vi.fn(),
      regexGrantRequests: vi.fn(),
      createRegexGrantRule: vi.fn(),
      changeRegexGrantRule: vi.fn(),
      disableRegexGrantRule: vi.fn(),
      excludeRegexGrant: vi.fn(),
      restoreRegexGrant: vi.fn(),
    },
    session: {
      read: vi.fn((operation: () => Promise<unknown>) => Promise.resolve(operation())),
      change: vi.fn((operation: (csrf: string) => Promise<unknown>) =>
        Promise.resolve(operation('csrf')),
      ),
    },
  }
})

vi.mock('@/lib/api', () => ({ adminApi: mocks.api }))
vi.mock('@/lib/session', () => ({
  session: { ...mocks.session, identity: { value: { id: 'owner', role: 'owner' } } },
  may: vi.fn(() => true),
}))
vi.mock('@/lib/use-page', () => ({
  usePage: vi.fn(() => ({
    page: {
      value: {
        items: [
          {
            schema: 'pilot',
            object_name: 'orders',
            kind: 'table',
            granted: false,
            direct_grant_state: 'registered',
            id: 'grant-1',
            manual_source: true,
            regex_rule_ids: [],
            approval_id: null,
            updated_at: null,
          },
        ],
        total: 1,
        limit: 10,
        offset: 0,
      },
    },
    loading: { value: false },
    fault: { value: null },
    reload: vi.fn(),
    previous: vi.fn(),
    next: vi.fn(),
  })),
}))

import ApprovalForm from '@/components/ApprovalForm.vue'
import DirectObjectGrantForm from '@/components/DirectObjectGrantForm.vue'
import GrantedSubjectObjects from '@/components/GrantedSubjectObjects.vue'
import RegexGrantRules from '@/components/RegexGrantRules.vue'
import RegexGrantPagination from '@/components/RegexGrantPagination.vue'
import RegexGrantTable from '@/components/RegexGrantTable.vue'

const subject = {
  subject_type: 'person',
  subject_id: 'on_fixture',
  name: 'Fixture',
  created_at: null,
  updated_at: null,
} as const
const formStubs = {
  ActionDialog: { template: '<div />' },
  DataTable: { template: '<div />' },
  RecordSheet: { template: '<div />' },
  FieldControl: { template: '<div />' },
  ErrorNotice: { template: '<div />' },
  Checkbox: { template: '<input type="checkbox" />' },
  RegexGrantPagination: { template: '<div />' },
  RegexGrantTable: { template: '<div />' },
}

afterEach(() => {
  vi.clearAllMocks()
  for (const mock of Object.values(mocks.api)) mock.mockReset()
})

describe('ApprovalForm', () => {
  it('validates object requests and submits both object and regex modes', async () => {
    const wrapper = mount(ApprovalForm, {
      props: { open: true },
      global: { stubs: formStubs },
    })
    const vm = wrapper.vm as any
    expect(await vm.save(new AbortController().signal)).toBe(false)
    vm.subject = subject
    vm.form.app_id = 'cli_fixture'
    vm.form.reason = 'reason'
    vm.chooseObject({ schema: 'pilot', object_name: 'orders' }, true)
    mocks.api.apply.mockResolvedValue(undefined)
    await vm.save(new AbortController().signal)
    expect(mocks.api.apply).toHaveBeenCalled()
    vm.chooseObject({ schema: 'pilot', object_name: 'orders' }, false)

    vm.mode = 'regex'
    await nextTick()
    vm.subject = subject
    vm.form.schema = 'pilot'
    vm.form.pattern = '^orders$'
    await vm.save(new AbortController().signal)
    expect(vm.errors).toHaveProperty('pattern')
    vm.preview = {
      items: [{ object_name: 'orders', state: 'effective' }],
      total: 1,
      limit: 10,
      offset: 0,
    }
    mocks.api.previewRegexGrants.mockResolvedValue(vm.preview)
    await vm.showPreview()
    expect(mocks.api.previewRegexGrants).toHaveBeenCalled()
    vm.form.reason = 'regex reason'
    mocks.api.applyRegex.mockResolvedValue(undefined)
    await vm.save(new AbortController().signal)
    expect(mocks.api.applyRegex).toHaveBeenCalled()
  })

  it('rejects mismatched subjects and reports preview failures', async () => {
    const wrapper = mount(ApprovalForm, {
      props: { open: true, initialMode: 'regex' },
      global: { stubs: formStubs },
    })
    const vm = wrapper.vm as any
    vm.mode = 'regex'
    await nextTick()
    vm.subjectKind = 'group'
    vm.chooseSubject(subject)
    expect(vm.subject).toBeNull()
    const group = { subject_type: 'group', subject_id: 'oc_fixture', name: 'Group' }
    vm.subject = group
    expect(vm.mode).toBe('regex')
    vm.form.app_id = 'cli_fixture'
    vm.form.schema = 'pilot'
    vm.form.pattern = '^orders$'
    mocks.session.change.mockRejectedValueOnce(new Error('preview failed'))
    await vm.showPreview()
    await flushPromises()
    expect(mocks.session.change).toHaveBeenCalled()
  })
})

describe('DirectObjectGrantForm and GrantedSubjectObjects', () => {
  it('selects catalog objects and saves a direct grant for the subject', async () => {
    mocks.api.createDirectGrants.mockResolvedValue({ created: 1, existing: 0 })
    const wrapper = mount(DirectObjectGrantForm, {
      props: { open: true, subject },
      global: { stubs: formStubs },
    })
    await flushPromises()
    const vm = wrapper.vm as any
    const item = {
      schema: 'pilot',
      object_name: 'orders',
      kind: 'table',
      granted: false,
      direct_grant_state: 'registered',
    }
    vm.choose(item, true)
    expect(vm.body.objects).toEqual([{ schema: 'pilot', object_name: 'orders' }])
    vm.choosePage(true)
    const { signal } = new AbortController()
    await vm.save(signal)
    vm.saved()
    expect(mocks.api.createDirectGrants).toHaveBeenCalledWith(
      subject.subject_type,
      subject.subject_id,
      { objects: [{ schema: 'pilot', object_name: 'orders' }] },
      'csrf',
      signal,
    )
    vm.choose(item, false)
  })

  it('selects and revokes individual and batch subject grants', async () => {
    mocks.api.revokeGrant.mockResolvedValue(undefined)
    mocks.api.revokeSubjectGrants.mockResolvedValue(undefined)
    const wrapper = mount(GrantedSubjectObjects, {
      props: { open: true, subject },
      global: { stubs: formStubs },
    })
    const vm = wrapper.vm as any
    const row = {
      id: 'grant-1',
      subject_type: 'person',
      subject_id: subject.subject_id,
      schema: 'pilot',
      object_name: 'orders',
      kind: 'table',
      manual_source: true,
      regex_rule_ids: [],
      approval_id: null,
      automatic_excluded: false,
      updated_at: null,
      revoked_at: null,
      created_at: '',
    }
    vm.choose(row, true)
    vm.choosePage(true)
    vm.startRevoke({ row })
    await vm.revoke(new AbortController().signal)
    vm.revoked()
    expect(vm.notice).toContain('对象授权')
    vm.startRevoke({ ids: ['grant-1'] })
    await vm.revoke(new AbortController().signal)
    vm.revoked()
    expect(vm.notice).toContain('所选 1')
  })
})

describe('RegexGrantRules', () => {
  it('loads, previews, edits, excludes and disables regex rules', async () => {
    const rule = {
      id: 'rule-1',
      subject_type: 'person',
      subject_id: subject.subject_id,
      app_id: null,
      schema: 'pilot',
      active_pattern: '^orders$',
      requested_pattern: null,
      approved_pattern: null,
      active_generation: 1,
      generation: 1,
      schema_allowed: true,
      oa_status: null,
      last_sync_at: null,
      last_sync_error: null,
    }
    mocks.api.regexGrantRules.mockResolvedValue({ items: [rule], total: 1, limit: 20, offset: 0 })
    mocks.api.regexGrantOptions.mockResolvedValue({
      apps: ['cli_fixture', 'cli_other'],
      schemas: ['pilot'],
      app_id: 'cli_fixture',
    })
    mocks.api.regexGrantExclusions.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 })
    mocks.api.regexGrantRequests.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 })
    mocks.api.previewRegexGrants.mockResolvedValue({
      items: [{ object_name: 'orders', state: 'will_grant' }],
      total: 1,
      limit: 20,
      offset: 0,
    })
    mocks.api.createRegexGrantRule.mockResolvedValue(undefined)
    mocks.api.disableRegexGrantRule.mockResolvedValue(undefined)
    mocks.api.excludeRegexGrant.mockResolvedValue(undefined)
    const wrapper = mount(RegexGrantRules, {
      props: { open: true, subject },
      global: {
        stubs: {
          ...formStubs,
          RecordSheet: { template: '<div><slot /></div>' },
          FieldControl: false,
          RegexGrantTable: false,
        },
      },
    })
    await flushPromises()
    const vm = wrapper.vm as any
    vm.start('new')
    await flushPromises()
    expect(
      wrapper
        .get('form')
        .findAll('select')
        .map((element) => element.attributes('id')),
    ).toEqual(['regex-grant-schema'])
    expect(wrapper.text()).toContain('主体级')
    vm.draft.schema = 'pilot'
    vm.draft.pattern = '^orders$'
    await vm.showPreview()
    expect(vm.preview.total).toBe(1)
    expect(mocks.api.previewRegexGrants.mock.calls.at(-1)?.[1]).toEqual({
      schema: 'pilot',
      pattern: '^orders$',
    })
    vm.markExclusion('orders', true)
    await vm.submit()
    expect(mocks.api.createRegexGrantRule.mock.calls.at(-1)?.[1]).toEqual({
      schema: 'pilot',
      pattern: '^orders$',
      exclude_objects: ['orders'],
    })
    vm.startAction({ kind: 'disable', rule })
    await vm.perform(new AbortController().signal)
    vm.acted()
    vm.startAction({ kind: 'exclude', rule, object: 'orders' })
    await vm.perform(new AbortController().signal)
    expect(mocks.api.excludeRegexGrant).toHaveBeenCalled()
    await vm.showDetails(rule)
    expect(vm.details.id).toBe('rule-1')
  })
})

describe('regex presentation components', () => {
  it('renders pagination controls and regex table branches', async () => {
    const pagination = mount(RegexGrantPagination, {
      props: { page: { items: [], total: 21, limit: 20, offset: 0 }, disabled: false },
    })
    await pagination.find('button:last-child').trigger('click')
    expect(pagination.emitted('page')).toEqual([[20]])
    const table = mount(RegexGrantTable, {
      props: {
        rules: [
          {
            id: 'r1',
            schema: 'pilot',
            app_id: 'cli',
            active_pattern: null,
            requested_pattern: null,
            approved_pattern: null,
            active_generation: null,
            oa_status: 'pending',
            oa_instance_code: null,
            schema_allowed: true,
            catalog_status: 'ok',
            last_sync_at: null,
            last_sync_error: 'error',
            oa_error: 'error',
          },
          {
            id: 'r2',
            schema: 'pilot',
            app_id: 'cli',
            active_pattern: '^a$',
            requested_pattern: '^b$',
            approved_pattern: '^b$',
            active_generation: 1,
            oa_status: 'pending',
            oa_instance_code: null,
            schema_allowed: true,
            catalog_status: 'ok',
            last_sync_at: null,
            last_sync_error: null,
            oa_error: null,
          },
        ],
      },
      slots: { actions: '<button>Action</button>' },
    })
    expect(table.text()).toContain('审批同步异常')
    expect(table.text()).toContain('申请：')
  })
})
