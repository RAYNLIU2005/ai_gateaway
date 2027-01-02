// @vitest-environment jsdom
/* eslint-disable @typescript-eslint/no-explicit-any */

import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { ref } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => {
  const source = () => ({
    page: { value: { items: [], total: 0, limit: 20, offset: 0 } },
    loading: { value: false },
    fault: { value: null },
    reload: vi.fn(),
    previous: vi.fn(),
    next: vi.fn(),
  })
  return {
    api: {
      dashboard: vi.fn(),
      catalogSettings: vi.fn(),
      participants: vi.fn(),
      globalSettings: vi.fn(),
      patchOptions: vi.fn(),
      updateCatalogSettings: vi.fn(),
      appCategories: vi.fn(),
      createAppCategory: vi.fn(),
      renameAppCategory: vi.fn(),
      deleteAppCategory: vi.fn(),
      registerApp: vi.fn(),
      updateApp: vi.fn(),
      checkAppPermissions: vi.fn(),
      deleteApp: vi.fn(),
      deleteToken: vi.fn(),
      issueToken: vi.fn(),
      revokeAppToken: vi.fn(),
      revokeLegacyToken: vi.fn(),
      createAdministrator: vi.fn(),
      updateAdministrator: vi.fn(),
      createFeishuSubject: vi.fn(),
      updateFeishuSubject: vi.fn(),
      decide: vi.fn(),
      revokeGrant: vi.fn(),
    },
    source,
    route: { name: 'dashboard', query: {} as Record<string, unknown> },
    router: { replace: vi.fn() },
    identity: { value: { id: 'owner-1', username: 'owner', role: 'owner' } },
    session: {
      read: vi.fn((operation: () => Promise<unknown>) => operation()),
      change: vi.fn((operation: (csrf: string) => Promise<unknown>) => operation('csrf')),
      login: vi.fn(),
      logout: vi.fn(),
    },
    records: [] as ReturnType<typeof source>[],
  }
})

vi.mock('vue-router', () => ({
  useRoute: () => mocks.route,
  useRouter: () => mocks.router,
  onBeforeRouteLeave: vi.fn(),
  RouterLink: { template: '<a><slot /></a>' },
  RouterView: { template: '<div><slot /></div>' },
}))
vi.mock('@/components/ui/sidebar', () => {
  const Box = { template: '<div><slot /></div>' }
  return {
    Sidebar: Box,
    SidebarContent: Box,
    SidebarFooter: Box,
    SidebarGroup: Box,
    SidebarGroupLabel: Box,
    SidebarHeader: Box,
    SidebarMenu: Box,
    SidebarMenuButton: Box,
    SidebarMenuItem: Box,
    SidebarInset: Box,
    SidebarProvider: Box,
    SidebarTrigger: Box,
    useSidebar: () => ({ setOpenMobile: vi.fn() }),
  }
})
vi.mock('@/lib/session', async () => {
  const { ref } = await import('vue')
  return {
    session: { ...mocks.session, identity: ref(mocks.identity.value) },
    may: vi.fn(() => true),
  }
})
vi.mock('@/lib/api', () => ({ adminApi: mocks.api }))
vi.mock('@/lib/use-page', () => ({
  usePage: vi.fn(() => {
    const value = mocks.source()
    mocks.records.push(value)
    return value
  }),
}))
vi.mock('@/lib/use-record-detail', () => ({
  useRecordDetail: vi.fn(() => ({
    item: ref(null),
    isOpen: ref(false),
    loading: ref(false),
    fault: ref(null),
    open: vi.fn(),
    close: vi.fn(),
    reload: vi.fn(),
  })),
}))
vi.mock('@/lib/use-request-filter', () => ({ useRequestFilter: () => ({ value: '' }) }))
vi.mock('@/features/execution/use-sql-original', () => ({
  useSqlOriginal: () => ({
    text: { value: null },
    error: { value: null },
    loading: { value: false },
    reveal: vi.fn(),
    hide: vi.fn(),
  }),
}))
vi.mock('@/features/execution/sql-execution', () => ({
  executeSqlTest: vi.fn(),
  executionTokenError: (value: string) =>
    value && !value.startsWith('qgw_') ? 'Invalid token' : null,
  SqlExecutionError: class SqlExecutionError extends Error {
    constructor(
      readonly code: string,
      message: string,
      readonly requestId?: string,
    ) {
      super(message)
    }
  },
}))

import DashboardPage from '@/features/analytics/pages/DashboardPage.vue'
import CatalogSettingsPage from '@/features/settings/pages/CatalogSettingsPage.vue'
import GatewayAppsPage from '@/features/applications/pages/GatewayAppsPage.vue'
import AppCategoriesPage from '@/features/applications/pages/AppCategoriesPage.vue'
import AdministratorsPage from '@/features/identity/pages/AdministratorsPage.vue'
import FeishuSubjectsPage from '@/features/identity/pages/FeishuSubjectsPage.vue'
import ObjectsPage from '@/features/catalog/pages/ObjectsPage.vue'
import PermissionsPage from '@/features/authorization/pages/PermissionsPage.vue'
import ApprovalsPage from '@/features/approvals/pages/ApprovalsPage.vue'
import SqlTestPage from '@/features/execution/pages/SqlTestPage.vue'
import LoginPage from '@/features/identity/pages/LoginPage.vue'
import AdminShell from '@/workspaces/admin/AdminShell.vue'
import AuditPage from '@/features/audit/pages/AuditPage.vue'
import SqlRequestsPage from '@/features/execution/pages/SqlRequestsPage.vue'
import AppSidebar from '@/workspaces/admin/AppSidebar.vue'
import { executeSqlTest } from '@/features/execution/sql-execution'
import { usePage } from '@/lib/use-page'
import { useRecordDetail } from '@/lib/use-record-detail'

const simpleStubs = {
  PageTitle: {
    props: ['title'],
    template: '<section>{{ title }}<slot name="actions" /></section>',
  },
  ErrorNotice: { template: '<div />' },
  DataTable: { template: '<div />' },
  DetailState: { template: '<div />' },
  RecordSheet: { template: '<div />' },
  ActionDialog: { template: '<div />' },
  ApprovalForm: { template: '<div />' },
  DirectObjectGrantForm: { template: '<div />' },
  GrantedSubjectObjects: { template: '<div />' },
  ObjectGrants: { template: '<div />' },
  RegexGrantRules: { template: '<div />' },
  FieldControl: { template: '<div />' },
}

function mountPage(component: unknown) {
  return mount(component as never, { global: { stubs: simpleStubs } })
}

afterEach(() => {
  vi.clearAllMocks()
  mocks.route.name = 'dashboard'
  mocks.route.query = {}
  mocks.records.length = 0
  for (const mock of Object.values(mocks.api)) mock.mockReset()
})

describe('dashboard and configuration pages', () => {
  it('creates, renames and deletes App categories', async () => {
    const wrapper = mountPage(AppCategoriesPage)
    const vm = wrapper.vm as any
    const signal = new AbortController().signal
    vm.start()
    vm.form.name = '数据分析'
    mocks.api.createAppCategory.mockResolvedValue({ name: '数据分析' })
    await vm.save(signal)
    vm.saved()
    expect(mocks.api.createAppCategory).toHaveBeenCalledWith({ name: '数据分析' }, 'csrf', signal)
    const row = { name: '数据分析', app_count: 0, created_at: '', updated_at: '' }
    vm.start(row)
    vm.form.name = '报表'
    mocks.api.renameAppCategory.mockResolvedValue({ name: '报表' })
    await vm.save(signal)
    expect(mocks.api.renameAppCategory).toHaveBeenCalledWith(
      '数据分析',
      { name: '报表' },
      'csrf',
      signal,
    )
    vm.startDelete(row)
    mocks.api.deleteAppCategory.mockResolvedValue(undefined)
    await vm.remove(signal)
    vm.deleted()
    expect(mocks.api.deleteAppCategory).toHaveBeenCalledWith('数据分析', 'csrf', signal)
    wrapper.unmount()
  })

  it('renders dashboard data, empty objects and refreshes the selected range', async () => {
    mocks.api.dashboard.mockResolvedValue({
      counts: {
        total: 1,
        succeeded: 1,
        failed: 0,
        denied: 0,
        timed_out: 0,
        cancelled: 0,
        executing: 0,
      },
      pending_approvals: 0,
      granularity: 'day',
      trend: [{ start: '2026-12-24', total: 1 }],
      objects: [],
    })
    const wrapper = mountPage(DashboardPage)
    await flushPromises()
    expect(wrapper.text()).toContain('运行概览')
    expect(wrapper.text()).toContain('策略与权限拒绝')
    expect(wrapper.text()).toContain('没有可归属')
    const vm = wrapper.vm as unknown as { refresh: number; range: string }
    vm.refresh++
    vm.range = 'today'
    await flushPromises()
    expect(mocks.api.dashboard).toHaveBeenCalled()
  })

  it('loads and saves catalog rules, including validation and API failures', async () => {
    const settings = { excluded_schemas: ['public'], excluded_prefixes: ['dev_'], updated_at: null }
    mocks.api.catalogSettings.mockResolvedValue(settings)
    mocks.api.globalSettings.mockResolvedValue({ options: {} })
    mocks.api.updateCatalogSettings.mockResolvedValue(settings)
    const wrapper = mountPage(CatalogSettingsPage)
    await flushPromises()
    const vm = wrapper.vm as any
    expect(vm.loaded).toBe(true)
    mocks.api.patchOptions.mockResolvedValueOnce({ options: { sample: true } })
    vm.optionPatch = '{"sample":true}'
    await vm.saveOptions()
    expect(vm.options).toEqual({ sample: true })
    vm.draft.schemas = 'a'.repeat(64)
    await vm.save()
    expect(vm.errors.schemas).toBeTruthy()
    vm.draft.schemas = 'public\nanalytics'
    vm.draft.prefixes = 'dev_'
    await vm.save()
    expect(mocks.api.updateCatalogSettings).toHaveBeenCalledWith(
      { excluded_schemas: ['public', 'analytics'], excluded_prefixes: ['dev_'] },
      'csrf',
      expect.any(AbortSignal),
    )
    mocks.api.updateCatalogSettings.mockRejectedValueOnce(new Error('save failed'))
    await vm.save()
    expect(vm.fault).toBeTruthy()
  })
})

describe('administration pages', () => {
  it('validates and saves gateway applications', async () => {
    const wrapper = mountPage(GatewayAppsPage)
    const vm = wrapper.vm as any
    vm.start()
    await vm.save(new AbortController().signal)
    expect(vm.error).toContain('填写')
    vm.form.display_name = 'Fixture App'
    vm.form.app_id = 'bad'
    await vm.save(new AbortController().signal)
    expect(vm.error).toContain('有效')
    vm.form.app_id = 'cli_fixture'
    mocks.api.registerApp.mockResolvedValue({ app_id: 'cli_fixture' })
    await vm.save(new AbortController().signal)
    vm.saved()
    expect(mocks.records[0]?.reload).toHaveBeenCalled()
    vm.start({
      app_id: 'cli_fixture',
      display_name: 'Fixture',
      status: 'pending',
      enabled_capabilities: [],
      active_tokens: 0,
      last_call_at: null,
      source_id: 'department',
    })
    vm.form.status = 'enabled'
    vm.form.enabled_capabilities = []
    await vm.save(new AbortController().signal)
    expect(vm.error).toContain('能力')
  })

  it('loads app details independently of the list and does not fetch unscoped tokens by default', () => {
    const normal = mountPage(GatewayAppsPage)
    const tokenOptions = vi.mocked(usePage).mock.calls.at(-1)?.[1]
    expect((tokenOptions?.enabled as () => boolean)()).toBe(false)
    normal.unmount()

    mocks.route.query = { app_id: 'cli_not_on_first_page' }
    const selected = mountPage(GatewayAppsPage)
    const appDetail = vi.mocked(useRecordDetail).mock.results.at(-1)?.value
    expect(appDetail.open).toHaveBeenCalledWith('cli_not_on_first_page')
    expect(selected.find('#app-tokens').exists()).toBe(true)
    selected.unmount()

    mocks.route.query = { legacy_tokens: '1', record_id: 'a'.repeat(32) }
    const legacy = mountPage(GatewayAppsPage)
    const legacyOptions = vi.mocked(usePage).mock.calls.at(-1)?.[1]
    expect((legacyOptions?.enabled as () => boolean)()).toBe(true)
    expect(legacyOptions?.recordId).toHaveProperty('value', 'a'.repeat(32))
    expect(legacyOptions?.tokenAppId).toHaveProperty('value', undefined)
    expect(legacy.find('#app-tokens').exists()).toBe(true)
    legacy.unmount()
  })

  it('checks the selected Feishu app permissions and displays grants after a retry', async () => {
    mocks.route.query = { app_id: 'cli_fixture' }
    mocks.api.checkAppPermissions.mockRejectedValueOnce(new Error('Feishu unavailable'))
    mocks.api.checkAppPermissions.mockResolvedValueOnce({
      scopes: [
        { scope_name: 'im:chat:readonly', grant_status: 1, scope_type: 'tenant' },
        { scope_name: 'contact:user.base:readonly', grant_status: 2, scope_type: null },
      ],
    })
    const wrapper = mount(GatewayAppsPage, {
      attachTo: document.body,
      global: { stubs: simpleStubs },
    })
    const detail = vi.mocked(useRecordDetail).mock.results.at(-1)?.value
    detail.item.value = {
      app_id: 'cli_fixture',
      display_name: 'Fixture App',
      status: 'pending',
      enabled_capabilities: [],
    }
    await flushPromises()
    const buttons = () => wrapper.findAll('button')
    await buttons()
      .find((button) => button.text() === '飞书权限')!
      .trigger('click')
    await buttons()
      .find((button) => button.text() === '检查权限')!
      .trigger('click')
    await flushPromises()
    expect(mocks.api.checkAppPermissions).toHaveBeenCalledWith(
      'cli_fixture',
      'csrf',
      expect.any(AbortSignal),
    )
    const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
    await dialog
      .findAll('button')
      .find((button) => button.text() === '重新检查')!
      .trigger('click')
    await flushPromises()
    const rows = dialog.findAll('tbody tr').map((row) => row.text())
    expect(rows).toEqual([
      expect.stringMatching(/im:chat:readonly.*已授权/),
      expect.stringMatching(/contact:user.base:readonly.*未授权/),
    ])
    wrapper.unmount()
  })

  it('registers Feishu credentials and displays the automatically issued token once', async () => {
    const wrapper = mountPage(GatewayAppsPage)
    const vm = wrapper.vm as any
    const signal = new AbortController().signal
    vm.start()
    Object.assign(vm.form, { app_id: 'cli_fixture', display_name: 'Fixture' })
    expect(await vm.save(signal)).toBe(false)
    expect(mocks.api.registerApp).not.toHaveBeenCalled()
    vm.appSecret = 'fixture-app-secret'
    vm.form.enabled_capabilities = ['list_tables']
    mocks.api.registerApp.mockResolvedValue({
      app_id: 'cli_fixture',
      initial_token: { token: 'fixture-once' },
    })
    await vm.save(signal)
    vm.appOpen = false
    vm.saved()
    expect(vm.appSecret).toBe('')
    expect(mocks.api.registerApp).toHaveBeenCalledWith(
      {
        app_id: 'cli_fixture',
        display_name: 'Fixture',
        category: '未分类',
        app_secret: 'fixture-app-secret',
        enabled_capabilities: ['list_tables'],
      },
      'csrf',
      signal,
    )
    expect(vm.createdAppId).toBe('cli_fixture')
    expect(vm.raw).toBe('fixture-once')
    vm.forget()
    expect(vm.raw).toBe('')
    wrapper.unmount()
  })

  it('deletes a revoked token and closes the selected app after deletion', async () => {
    mocks.route.query = { app_id: 'cli_fixture' }
    const wrapper = mountPage(GatewayAppsPage)
    const vm = wrapper.vm as any
    const signal = new AbortController().signal
    const app = { app_id: 'cli_fixture', display_name: 'Fixture', category: '未分类' }
    vm.startDelete({
      type: 'token',
      row: { ...app, id: 'token', name: 'Old', revoked_at: '2026-01-01' },
    })
    await vm.deleteRecord(signal)
    expect(mocks.api.deleteToken).toHaveBeenCalledWith(app.app_id, 'token', 'csrf', signal)
    vm.recordDeleted()
    expect(mocks.records[2]?.reload).toHaveBeenCalled()
    vm.startDelete({ type: 'app', row: app })
    await vm.deleteRecord(signal)
    expect(mocks.api.deleteApp).toHaveBeenCalledWith(app.app_id, 'csrf', signal)
    vm.recordDeleted()
    expect(mocks.router.replace).toHaveBeenCalledWith({ name: 'gateway-apps' })
    wrapper.unmount()
  })

  it('validates token issue, reveals, copies and revokes tokens', async () => {
    Object.assign(navigator, { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } })
    const wrapper = mountPage(GatewayAppsPage)
    const vm = wrapper.vm as any
    vm.startToken({
      app_id: 'cli_fixture',
      display_name: 'Fixture App',
      category: '未分类',
      status: 'pending',
    })
    await vm.issueToken(new AbortController().signal)
    expect(vm.tokenErrors.name).toBeTruthy()
    Object.assign(vm.tokenForm, { name: 'Token', expires_in_days: '30' })
    mocks.api.issueToken.mockResolvedValue({ token: 'qgw_secret' })
    await vm.issueToken(new AbortController().signal)
    expect(mocks.api.issueToken).toHaveBeenCalledWith(
      'cli_fixture',
      { name: 'Token', expires_in_days: 30 },
      'csrf',
      expect.any(AbortSignal),
    )
    vm.tokenIssued()
    await vm.copy()
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith('qgw_secret')
    const row = {
      id: 'token',
      name: 'Token',
      app_id: 'cli_fixture',
      expires_at: '2999-01-01',
      revoked_at: null,
      app_status: 'pending',
    }
    vm.startRevoke(row)
    mocks.api.revokeAppToken.mockResolvedValue(undefined)
    await vm.revokeToken(new AbortController().signal)
    vm.tokenRevoked()
    expect(mocks.api.revokeAppToken).toHaveBeenCalledWith(
      'cli_fixture',
      'token',
      'csrf',
      expect.any(AbortSignal),
    )
    vm.forget()
    expect(vm.raw).toBe('')
    expect(vm.tokenNotice).toContain('撤销')
  })

  it('validates administrator and Feishu subject forms', async () => {
    const admins = mountPage(AdministratorsPage)
    const adminVm = admins.vm as any
    adminVm.start(null)
    await adminVm.save(new AbortController().signal)
    expect(adminVm.errors.username).toBeTruthy()
    adminVm.form.username = 'fixture'
    mocks.api.createAdministrator.mockResolvedValue({})
    await adminVm.save(new AbortController().signal)
    adminVm.saved()

    const subjects = mountPage(FeishuSubjectsPage)
    const subjectVm = subjects.vm as any
    mocks.api.participants.mockResolvedValueOnce({ items: [], total: 0 })
    subjectVm.viewParticipants({ subject_id: 'oc_demo', subject_type: 'group' })
    await flushPromises()
    expect(mocks.api.participants).toHaveBeenCalledWith('oc_demo', 0, expect.any(AbortSignal))
    subjectVm.start(null)
    await subjectVm.save(new AbortController().signal)
    expect(subjectVm.errors.name).toBeTruthy()
    Object.assign(subjectVm.form, {
      subject_type: 'person',
      subject_id: 'on_fixture',
      name: 'Fixture',
    })
    mocks.api.createFeishuSubject.mockResolvedValue({})
    await subjectVm.save(new AbortController().signal)
    subjectVm.saved()
    subjectVm.search()
    subjectVm.clearKeyword()
    subjectVm.directlyGranted({
      created: 1,
      existing: 2,
      audit_event_id: '1',
    })
    expect(subjectVm.notice).toContain('已新增')
  })
})

describe('authorization and SQL pages', () => {
  it('filters objects and opens grant details', async () => {
    const wrapper = mountPage(ObjectsPage)
    const vm = wrapper.vm as any
    vm.schema = ' pilot '
    vm.keyword = ' orders '
    vm.kind = 'table'
    vm.search()
    expect(vm.filters).toEqual({ schema: 'pilot', keyword: 'orders', kind: 'table' })
    vm.clear()
    expect(vm.hasFilters).toBe(false)

    const permissions = mountPage(PermissionsPage)
    const permissionVm = permissions.vm as any
    permissionVm.subjectKeyword = ' Fixture '
    permissionVm.subjectType = 'person'
    permissionVm.status = 'active'
    permissionVm.source = 'approval'
    permissionVm.search()
    expect(permissionVm.filters).toEqual({
      subject_search: 'Fixture',
      subject_type: 'person',
      status: 'active',
      source: 'approval',
    })
    permissionVm.clear()
    expect(permissionVm.hasFilters).toBe(false)
    const row = {
      id: 'grant',
      subject_type: 'person',
      subject_id: 'ou_fixture',
      app_id: 'cli_fixture',
      subject_name: 'Fixture',
      schema: 'pilot',
      object_name: 'orders',
      approval_id: null,
      manual_source: true,
      regex_rule_ids: [],
      created_at: '',
      revoked_at: null,
      updated_at: null,
    }
    permissionVm.view(row)
    permissionVm.startRevoke(row)
    mocks.api.revokeGrant.mockResolvedValue(undefined)
    await permissionVm.revoke(new AbortController().signal)
    permissionVm.revoked()
    expect(permissionVm.notice).toContain('撤销')
  })

  it('prepares SQL drafts, obtains an app token, runs queries and looks up records', async () => {
    const wrapper = mountPage(SqlTestPage)
    const vm = wrapper.vm as any
    vm.sql = 'SELECT 1'
    vm.parameters = ''
    vm.prepare('sql')
    expect(vm.draft.mode).toBe('sql')
    Object.assign(vm.context, {
      chat_type: 'group',
      chat_id: 'oc_fixture',
      sender_open_id: 'ou_fixture',
      app_id: 'cli_fixture',
      message_id: 'om_fixture',
    })
    mocks.api.issueToken.mockResolvedValue({ token: 'qgw_fixture' })
    vi.mocked(executeSqlTest).mockResolvedValueOnce({
      request_id: 'a'.repeat(32),
      columns: ['id'],
      rows: [[1]],
      row_count: 1,
      truncated: false,
    })
    await vm.run()
    expect(mocks.api.issueToken).toHaveBeenCalledWith(
      'cli_fixture',
      { name: 'SQL 运行验证', expires_in_days: 1 },
      'csrf',
      expect.any(AbortSignal),
    )
    expect(vm.result.request_id).toHaveLength(32)
    vm.requestId = 'bad'
    vm.lookUp()
    expect(vm.requestError).toBeTruthy()
    vm.requestId = 'A'.repeat(32)
    vm.lookUp()
  })
})

describe('record and approval pages', () => {
  it('opens approval forms and decides local approvals', async () => {
    const wrapper = mountPage(ApprovalsPage)
    const vm = wrapper.vm as any
    vm.startApply()
    vm.applied('objects')
    vm.startDecision({ id: 'approval-1', requested_by: 'other', oa_status: null })
    vm.form.reason = 'reviewed'
    mocks.api.decide.mockResolvedValue(undefined)
    await vm.decide(new AbortController().signal)
    vm.decided()
    expect(mocks.api.decide).toHaveBeenCalled()
    expect(vm.notice).toContain('审批已批准')
  })

  it('mounts audit and SQL request record pages with their filters', () => {
    mocks.route.name = 'audit-events'
    mocks.route.query = { category: 'permissions' }
    expect(mountPage(AuditPage).text()).toContain('权限变更')
    mocks.route.name = 'sql-requests'
    expect(mountPage(SqlRequestsPage).text()).toContain('SQL 执行记录')
  })
})

describe('shell and login pages', () => {
  it('logs out from the shell and renders sidebar navigation', async () => {
    const shell = mountPage(AdminShell)
    const shellVm = shell.vm as any
    await shellVm.logout()
    expect(mocks.session.logout).toHaveBeenCalled()
    expect(mocks.router.replace).toHaveBeenCalledWith({ name: 'login' })
    const sidebar = mountPage(AppSidebar)
    expect(sidebar.text()).toContain('Gateway')
    expect(sidebar.text()).toContain('SQL 执行记录')
  })

  it('validates login before calling the session', async () => {
    const wrapper = mountPage(LoginPage)
    await wrapper.find('form').trigger('submit')
    expect(mocks.session.login).not.toHaveBeenCalled()
    const vm = wrapper.vm as any
    vm.fields.username = ' fixture '
    vm.fields.password = 'password'
    await vm.login()
    expect(mocks.session.login).toHaveBeenCalledWith(
      expect.objectContaining({ username: 'fixture' }),
      expect.any(AbortSignal),
    )
  })
})
