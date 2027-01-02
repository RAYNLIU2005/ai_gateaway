<script setup lang="ts">
import { computed, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue'
import { onBeforeRouteLeave, RouterLink, useRoute, useRouter } from 'vue-router'
import { Copy, KeyRound, LoaderCircle, Plus } from '@lucide/vue'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import DetailState from '@/components/DetailState.vue'
import ErrorNotice from '@/components/ErrorNotice.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { adminApi } from '@/lib/api'
import {
  appCapabilities,
  appStatuses,
  type AppCapability,
  type AppStatus,
  type ExecutionToken,
  type GatewayApp,
  type GatewayAppPermissions,
  type SqlRequestSummary,
} from '@/lib/contracts'
import { displayTime } from '@/lib/display'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { useRecordDetail } from '@/lib/use-record-detail'
import { limits, parseDays, requiredFields, type FieldErrors } from '@/lib/validation'

const route = useRoute()
const router = useRouter()
const appSearch = ref('')
const keyword = ref('')
const apps = usePage('gateway-apps', { catalogSearch: appSearch })
const tokenRecordId = computed(() =>
  typeof route.query.record_id === 'string' ? route.query.record_id.trim() || undefined : undefined,
)
const legacyTokens = computed(() => route.query.legacy_tokens === '1')
const selectedAppId = computed(() =>
  typeof route.query.app_id === 'string' ? route.query.app_id.trim() || undefined : undefined,
)
const detail = useRecordDetail('gateway-apps')
const { item: selectedApp, loading: appLoading, fault: appFault } = detail
function openDetail() {
  if (selectedAppId.value) detail.open(selectedAppId.value)
  else detail.close()
}
watch([selectedAppId, () => session.identity.value], openDetail, { immediate: true })
const appTab = ref<'overview' | 'requests' | 'tokens' | 'feishu'>('overview')
watch(
  [selectedAppId, tokenRecordId, () => route.hash],
  () => {
    appTab.value = tokenRecordId.value || route.hash === '#app-tokens' ? 'tokens' : 'overview'
  },
  { immediate: true },
)
const requests = usePage('sql-requests', {
  enabled: () => !!selectedAppId.value && appTab.value === 'requests',
  sqlRequestFilter: () => ({ app_id: selectedAppId.value }),
})
const requestColumns: Column<SqlRequestSummary>[] = [
  { key: 'created_at', title: '时间', value: (row) => displayTime(row.created_at) },
  { key: 'subject_name', title: '授权主体', value: (row) => row.subject_name || row.subject_key },
  { key: 'status', title: '状态' },
  { key: 'elapsed_ms', title: '耗时（ms）', value: (row) => row.elapsed_ms },
]
const tokens = usePage('execution-tokens', {
  enabled: () =>
    (!!selectedAppId.value && appTab.value === 'tokens') ||
    !!tokenRecordId.value ||
    legacyTokens.value,
  recordId: tokenRecordId,
  tokenAppId: selectedAppId,
})
const editable = computed(() => may('manageTokens'))
const canIssue = (app: GatewayApp) => editable.value && ['enabled', 'pending'].includes(app.status)
const connectionLink = (appId: string, recordId?: string) => ({
  name: 'gateway-apps',
  query: { app_id: appId, ...(recordId ? { record_id: recordId } : {}) },
  ...(recordId ? { hash: '#app-tokens' } : {}),
})
const tokenApp = shallowRef<GatewayApp>()
const appOpen = ref(false)
const permissionsOpen = ref(false)
const permissionsApp = shallowRef<GatewayApp>()
const permissionsResult = shallowRef<GatewayAppPermissions>()
const permissionsError = shallowRef<unknown>(null)
const permissionsLoading = ref(false)
let permissionsController: AbortController | undefined
const tokenOpen = ref(false)
const revokeOpen = ref(false)
const deleteOpen = ref(false)
const deleting = shallowRef<
  { type: 'app'; row: GatewayApp } | { type: 'token'; row: ExecutionToken }
>()
const appTarget = shallowRef<GatewayApp>()
const revoking = shallowRef<ExecutionToken | null>(null)
const notice = ref('')
const error = ref('')
const tokenErrors = ref<FieldErrors>({})
const tokenNotice = ref('')
const form = reactive({
  app_id: '',
  display_name: '',
  category: '未分类',
  status: 'pending' as AppStatus,
  enabled_capabilities: [] as AppCapability[],
})
const tokenForm = reactive({ name: '', expires_in_days: '730' })
const appSecret = ref('')
watch(
  appOpen,
  (open) => {
    if (!open) appSecret.value = ''
  },
  { flush: 'sync' },
)
const createdAppId = ref<string>()
const revealOpen = ref(false)
const raw = ref('')
const copyNotice = ref('')
const tokenText = ref<HTMLElement>()
let fresh = ''
const categories = ref<string[]>(['未分类'])
let categoryController: AbortController | undefined

const capabilities = Object.keys(appCapabilities) as AppCapability[]
const statuses: AppStatus[] = ['pending', 'enabled', 'disabled', 'revoked']
const categoryChoices = computed(() =>
  Array.from(new Set(['未分类', ...categories.value, form.category].filter(Boolean))),
)
const appColumns: Column<GatewayApp>[] = [
  { key: 'display_name', title: '应用名称', value: (app) => app.display_name },
  { key: 'category', title: '分类', value: (app) => app.category },

  { key: 'status', title: '查询状态', value: (app) => appStatuses[app.status] },
  {
    key: 'enabled_capabilities',
    title: '能力',
    value: (app) => app.enabled_capabilities.map((key) => appCapabilities[key]).join('、') || '—',
  },
  {
    key: 'app_secret_configured',
    title: 'App Secret',
    value: (app) => (app.app_secret_configured ? '已保存' : '未入库'),
  },
  { key: 'active_tokens', title: '未过期且未撤销', value: (app) => String(app.active_tokens) },
  { key: 'last_call_at', title: '最近 SQL 调用', value: (app) => displayTime(app.last_call_at) },
]
const tokenColumns: Column<ExecutionToken>[] = [
  { key: 'name', title: '令牌名称', value: (row) => row.name },
  { key: 'status', title: '状态' },
  {
    key: 'app_status',
    title: '应用状态',
    value: (row) => (row.app_status ? appStatuses[row.app_status] : '未登记'),
  },
  { key: 'app_id', title: '绑定应用', mono: true, value: (row) => row.app_id },
  {
    key: 'last_call_at',
    title: '最近 SQL 调用',
    value: (row) => displayTime(row.last_call_at ?? null),
  },
  { key: 'expires_at', title: '到期时间', value: (row) => displayTime(row.expires_at) },
  { key: 'created_at', title: '签发时间', value: (row) => displayTime(row.created_at) },
  { key: 'revoked_at', title: '撤销时间', value: (row) => displayTime(row.revoked_at) },
  { key: 'id', title: '令牌 ID', mono: true, value: (row) => row.id },
  { key: 'updated_at', title: '更新时间', value: (row) => displayTime(row.updated_at) },
]
function tokenStatus(row: ExecutionToken) {
  if (row.revoked_at) return 'revoked'
  return new Date(row.expires_at).valueOf() <= Date.now() ? 'expired' : 'active'
}
function forget() {
  if (tokenText.value) tokenText.value.textContent = ''
  raw.value = ''
  fresh = ''
  copyNotice.value = ''
  revealOpen.value = false
}
function hideSensitive() {
  forget()
  tokenOpen.value = false
  appOpen.value = false
  permissionsOpen.value = false
  revokeOpen.value = false
  deleteOpen.value = false
  deleting.value = undefined
  createdAppId.value = undefined
}
window.addEventListener('pagehide', hideSensitive)
onBeforeRouteLeave(hideSensitive)
watch([selectedAppId, tokenRecordId, legacyTokens], hideSensitive, { flush: 'sync' })
watch(() => session.identity.value, hideSensitive, { flush: 'sync' })
onScopeDispose(() => {
  forget()
  categoryController?.abort()
  resetPermissionCheck()
  window.removeEventListener('pagehide', hideSensitive)
})
async function loadCategories() {
  categoryController?.abort()
  const pending = new AbortController()
  categoryController = pending
  try {
    const page = await session.read(
      () => adminApi.appCategories(100, 0, pending.signal),
      pending.signal,
    )
    if (!pending.signal.aborted)
      categories.value = Array.from(new Set(['未分类', ...page.items.map((item) => item.name)]))
  } catch {
    // Keep the default and current value available when the optional list refresh fails.
  } finally {
    if (categoryController === pending) categoryController = undefined
  }
}
function resetPermissionCheck() {
  permissionsController?.abort()
  permissionsController = undefined
  permissionsApp.value = undefined
  permissionsResult.value = undefined
  permissionsError.value = null
  permissionsLoading.value = false
}
watch(
  permissionsOpen,
  (open) => {
    if (!open) resetPermissionCheck()
  },
  { flush: 'sync' },
)
async function checkPermissions(app: GatewayApp) {
  resetPermissionCheck()
  permissionsApp.value = app
  permissionsOpen.value = true
  const pending = new AbortController()
  permissionsController = pending
  permissionsLoading.value = true
  try {
    const result = await session.change(
      (csrf) => adminApi.checkAppPermissions(app.app_id, csrf, pending.signal),
      pending.signal,
      'manageTokens',
    )
    if (!pending.signal.aborted) permissionsResult.value = result
  } catch (failure) {
    if (!pending.signal.aborted) permissionsError.value = failure
  } finally {
    if (permissionsController === pending) permissionsLoading.value = false
  }
}
function start(app?: GatewayApp) {
  void loadCategories()
  forget()
  createdAppId.value = undefined
  appSecret.value = ''
  appTarget.value = app
  Object.assign(
    form,
    app
      ? { ...app, enabled_capabilities: [...app.enabled_capabilities] }
      : {
          app_id: '',
          display_name: '',
          category: '未分类',
          status: 'pending',
          enabled_capabilities: [],
        },
  )
  error.value = ''
  notice.value = ''
  appOpen.value = true
}
function startToken(app: GatewayApp) {
  forget()
  tokenApp.value = app
  Object.assign(tokenForm, { name: '', expires_in_days: '730' })
  tokenErrors.value = {}
  tokenNotice.value = ''
  tokenOpen.value = true
}
async function save(signal: AbortSignal) {
  const { app_id, display_name, category, status, enabled_capabilities } = form
  error.value = ''
  if (!display_name.trim()) error.value = '请填写应用名称。'
  else if (!appTarget.value && !/^cli_[A-Za-z0-9_-]{1,124}$/.test(app_id.trim()))
    error.value = '请填写有效的飞书 App ID。'
  else if (appTarget.value && status === 'enabled' && !enabled_capabilities.length)
    error.value = '请至少启用一项查询能力。'
  else if (!appTarget.value && !appSecret.value.trim()) error.value = '请填写飞书 App Secret。'
  if (error.value) return false
  const secret = appSecret.value.trim()
  const app = appTarget.value
  if (app) {
    await session.change(
      (csrf) =>
        adminApi.updateApp(
          app.app_id,
          {
            display_name: display_name.trim(),
            category: category.trim(),
            status,
            enabled_capabilities,
            ...(secret ? { app_secret: secret } : {}),
          },
          csrf,
          signal,
        ),
      signal,
      'manageTokens',
    )
    return
  }
  const result = await session.change(
    (csrf) =>
      adminApi.registerApp(
        {
          app_id: app_id.trim(),
          display_name: display_name.trim(),
          category: category.trim(),
          app_secret: secret,
          enabled_capabilities,
        },
        csrf,
        signal,
      ),
    signal,
    'manageTokens',
  )
  if (!signal.aborted) {
    createdAppId.value = result.app_id
    fresh = result.initial_token?.token ?? ''
  }
}
function saved() {
  notice.value = appTarget.value ? '应用连接已保存。' : '应用连接已创建，初始执行令牌已签发。'
  showIssuedToken()
  void apps.reload()
  void detail.reload()
}
function validateToken(draft: typeof tokenForm, errors: typeof tokenErrors) {
  const { name, expires_in_days } = draft
  errors.value = requiredFields({ name: [name, '令牌名称', limits.name] })
  const days = parseDays(expires_in_days)
  if (days === null) errors.value.expires_in_days = `请输入 1–${limits.days} 之间的整数。`
  if (days === null || Object.keys(errors.value).length) return
  return { name: name.trim(), expires_in_days: days }
}
async function issueToken(signal: AbortSignal) {
  const app = tokenApp.value
  if (!app || !canIssue(app)) return false
  const token = validateToken(tokenForm, tokenErrors)
  if (!token) return false
  const result = await session.change(
    (csrf) => adminApi.issueToken(app.app_id, token, csrf, signal),
    signal,
    'manageTokens',
  )
  if (!signal.aborted) fresh = result?.token ?? ''
}
function showIssuedToken() {
  raw.value = fresh
  fresh = ''
  revealOpen.value = !!raw.value
}
function tokenIssued() {
  appTab.value = 'tokens'
  showIssuedToken()
  tokenNotice.value = raw.value ? '执行令牌已签发。' : '签发完成，请刷新令牌列表确认状态。'
  void tokens.reload()
  void apps.reload()
  void detail.reload()
}
function startRevoke(row: ExecutionToken) {
  revoking.value = row
  tokenNotice.value = ''
  revokeOpen.value = true
}
async function revokeToken(signal: AbortSignal) {
  const row = revoking.value
  if (!row) return false
  await session.change(
    (csrf) =>
      selectedAppId.value || row.app_status
        ? adminApi.revokeAppToken(row.app_id, row.id, csrf, signal)
        : adminApi.revokeLegacyToken(row.id, csrf, signal),
    signal,
    'manageTokens',
  )
}
function tokenRevoked() {
  tokenNotice.value = '执行令牌已撤销。'
  revoking.value = null
  void tokens.reload()
  void apps.reload()
  void detail.reload()
}
function startDelete(target: NonNullable<typeof deleting.value>) {
  deleting.value = target
  deleteOpen.value = true
}
async function deleteRecord(signal: AbortSignal) {
  const target = deleting.value
  if (!target) return false
  await session.change(
    (csrf) =>
      target.type === 'app'
        ? adminApi.deleteApp(target.row.app_id, csrf, signal)
        : adminApi.deleteToken(target.row.app_id, target.row.id, csrf, signal),
    signal,
    'manageTokens',
  )
}
function recordDeleted() {
  const target = deleting.value
  deleting.value = undefined
  if (target?.type === 'app') {
    notice.value = '飞书应用连接已删除。'
    tokenNotice.value = ''
    createdAppId.value = undefined
    if (selectedAppId.value === target.row.app_id) void router.replace({ name: 'gateway-apps' })
  } else {
    tokenNotice.value = '执行令牌已删除。'
    void detail.reload()
  }
  void tokens.reload()
  void apps.reload()
}
async function copy() {
  if (!raw.value) return
  try {
    await navigator.clipboard.writeText(raw.value)
    if (revealOpen.value)
      copyNotice.value = '已复制。请粘贴到可信的凭证管理工具，并妥善处理剪贴板。'
  } catch {
    if (revealOpen.value) copyNotice.value = '无法访问剪贴板。请选择令牌文本后手动复制。'
  }
}
</script>

<template>
  <PageTitle
    eyebrow="应用接入"
    :title="selectedApp?.display_name ?? '应用连接'"
    :description="selectedApp?.app_id ?? '管理可信应用、调用能力与执行令牌。'"
  >
    <template v-if="selectedApp || editable" #actions>
      <template v-if="selectedApp">
        <Button variant="outline" as-child
          ><RouterLink :to="{ name: 'gateway-apps' }">返回应用列表</RouterLink></Button
        >
        <Button
          v-if="editable && selectedApp.status !== 'revoked'"
          variant="outline"
          @click="start(selectedApp)"
          >编辑连接</Button
        >
        <Button v-if="editable" as-child
          ><RouterLink :to="{ name: 'sql-test', query: { app_id: selectedApp.app_id } }"
            >联调验证</RouterLink
          ></Button
        >
      </template>
      <template v-else>
        <Button as-child variant="outline"
          ><RouterLink :to="{ name: 'app-categories' }">管理分类</RouterLink></Button
        ><Button @click="start()"><Plus aria-hidden="true" />创建连接</Button>
      </template>
    </template>
  </PageTitle>
  <p v-if="notice" role="status" class="rounded-lg border bg-accent p-3 text-sm">
    {{ notice }}
    <RouterLink
      v-if="createdAppId"
      class="ml-2 font-medium underline"
      :to="connectionLink(createdAppId)"
    >
      查看新连接
    </RouterLink>
  </p>
  <form
    v-if="!selectedAppId"
    class="flex flex-wrap gap-2"
    @submit.prevent="appSearch = keyword.trim()"
  >
    <input
      class="rounded-lg border bg-card px-3 text-sm"
      v-model="keyword"
      maxlength="128"
      placeholder="应用名称或 App ID"
      aria-label="检索应用"
    /><Button variant="outline">搜索</Button
    ><Button type="button" variant="ghost" @click="appSearch = keyword = ''">重置</Button>
  </form>
  <DataTable
    v-if="!selectedAppId"
    label="应用连接"
    empty="尚无已登记的应用。"
    :source="apps"
    :columns="appColumns"
    :item-key="(row) => row.app_id"
  >
    <template #cell="{ column, item }">
      <RouterLink
        v-if="column.key === 'display_name'"
        class="font-medium text-primary underline-offset-4 hover:underline"
        :to="connectionLink(item.app_id)"
        >{{ item.display_name }}</RouterLink
      >
      <template v-else>{{ column.value?.(item) ?? '—' }}</template>
    </template>
    <template v-if="editable" #actions="{ item }">
      <Button
        size="sm"
        variant="ghost"
        :aria-label="`检查 ${item.display_name} 的权限`"
        @click="checkPermissions(item)"
        >检查权限</Button
      >
      <Button
        size="sm"
        variant="ghost"
        class="text-destructive"
        :aria-label="`删除应用 ${item.display_name}`"
        @click="startDelete({ type: 'app', row: item })"
        >删除</Button
      >
    </template>
  </DataTable>
  <p v-if="tokenNotice" role="status" class="rounded-lg border bg-accent p-3 text-sm">
    {{ tokenNotice }}
  </p>
  <section
    v-if="selectedAppId || tokenRecordId || legacyTokens"
    id="app-tokens"
    aria-label="应用连接详情"
    class="data-panel overflow-hidden"
  >
    <div v-if="selectedAppId && !selectedApp" class="p-4">
      <DetailState :loading="appLoading" :error="appFault" @retry="detail.reload" />
      <RouterLink class="mt-2 inline-block underline" :to="{ name: 'gateway-apps' }"
        >返回应用连接列表</RouterLink
      >
    </div>
    <nav v-if="selectedApp" class="console-tabs px-4" aria-label="应用详情">
      <Button :aria-pressed="appTab === 'overview'" variant="ghost" @click="appTab = 'overview'"
        >连接概览</Button
      >
      <Button :aria-pressed="appTab === 'requests'" variant="ghost" @click="appTab = 'requests'"
        >执行记录</Button
      >
      <Button :aria-pressed="appTab === 'tokens'" variant="ghost" @click="appTab = 'tokens'"
        >执行令牌</Button
      >
      <Button
        v-if="editable"
        :aria-pressed="appTab === 'feishu'"
        variant="ghost"
        @click="appTab = 'feishu'"
        >飞书权限</Button
      >
    </nav>
    <div v-if="selectedApp && appTab === 'overview'" class="p-4 sm:p-5">
      <h2 class="font-semibold">应用信息</h2>
      <dl class="mt-4 grid gap-3 text-sm sm:grid-cols-3">
        <div>
          <dt class="text-muted-foreground">应用分类</dt>
          <dd class="mt-1">{{ selectedApp.category }}</dd>
        </div>
        <div>
          <dt class="text-muted-foreground">查询能力</dt>
          <dd class="mt-1">
            {{
              selectedApp.enabled_capabilities.map((key) => appCapabilities[key]).join('、') || '—'
            }}
          </dd>
        </div>
        <div>
          <dt class="text-muted-foreground">最近 SQL 调用</dt>
          <dd class="mt-1">{{ displayTime(selectedApp.last_call_at) }}</dd>
        </div>
        <div>
          <dt class="text-muted-foreground">连接状态</dt>
          <dd class="mt-1">{{ appStatuses[selectedApp.status] }}</dd>
        </div>
      </dl>
    </div>
    <DataTable
      v-if="selectedApp && appTab === 'requests'"
      label="应用执行记录"
      empty="尚无此应用的执行记录。"
      :source="requests"
      :columns="requestColumns"
      :item-key="(row) => row.request_id"
    >
      <template #cell="{ column, item }">
        <StatusBadge v-if="column.key === 'status'" :value="item.status" />
        <template v-else>{{ column.value?.(item) ?? '—' }}</template>
      </template>
      <template #actions="{ item }">
        <RouterLink
          class="console-link"
          :to="{ name: 'sql-requests', query: { request_id: item.request_id } }"
          >详情</RouterLink
        >
      </template>
    </DataTable>
    <div v-if="selectedApp && appTab === 'feishu' && editable" class="space-y-3 p-4 sm:p-5">
      <h2 class="font-semibold">飞书 API 权限</h2>
      <Button variant="outline" @click="checkPermissions(selectedApp)">检查权限</Button>
    </div>
    <DataTable
      v-if="
        (selectedApp && appTab === 'tokens') || (!selectedAppId && (tokenRecordId || legacyTokens))
      "
      :label="tokenRecordId ? '审计关联令牌' : selectedApp ? '连接令牌' : '历史令牌入口'"
      :empty="tokenRecordId ? '没有找到该令牌记录。' : '尚无令牌记录。'"
      :source="tokens"
      :columns="tokenColumns"
      :item-key="(row) => row.id"
    >
      <template #toolbar>
        <RouterLink
          v-if="tokenRecordId && selectedApp"
          class="text-sm underline"
          :to="{ ...connectionLink(selectedApp.app_id), hash: '#app-tokens' }"
          >查看此连接的所有令牌</RouterLink
        >
        <Button
          v-if="selectedApp && canIssue(selectedApp)"
          size="sm"
          @click="startToken(selectedApp)"
          ><KeyRound aria-hidden="true" />签发令牌</Button
        >
        <RouterLink v-if="!selectedApp" class="text-sm underline" :to="{ name: 'gateway-apps' }"
          >收起详情</RouterLink
        >
      </template>
      <template #cell="{ column, item }">
        <StatusBadge v-if="column.key === 'status'" :value="tokenStatus(item)" />
        <RouterLink
          v-else-if="column.key === 'app_id' && !selectedAppId && item.app_status"
          class="underline"
          :to="connectionLink(item.app_id, String(item.id))"
          >{{ item.app_id }}</RouterLink
        >
        <template v-else>{{ column.value?.(item) ?? '—' }}</template>
      </template>
      <template v-if="editable" #actions="{ item }">
        <Button
          v-if="!item.revoked_at"
          size="sm"
          variant="ghost"
          class="text-destructive"
          :aria-label="`撤销令牌 ${item.name}`"
          @click="startRevoke(item)"
          >撤销</Button
        >
        <Button
          size="sm"
          variant="ghost"
          class="text-destructive"
          :aria-label="`删除令牌 ${item.name}`"
          @click="startDelete({ type: 'token', row: item })"
          >删除</Button
        >
      </template>
    </DataTable>
  </section>
  <Dialog v-model:open="permissionsOpen">
    <DialogContent class="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-2xl">
      <DialogHeader>
        <DialogTitle>飞书应用权限</DialogTitle>
        <DialogDescription>
          {{ permissionsApp?.display_name }} · 当前租户的飞书 API 授权状态
        </DialogDescription>
      </DialogHeader>
      <p
        v-if="permissionsLoading"
        role="status"
        class="flex items-center gap-2 text-sm text-muted-foreground"
      >
        <LoaderCircle class="size-4 animate-spin" aria-hidden="true" />正在检查权限…
      </p>
      <ErrorNotice
        v-else-if="permissionsError"
        :error="permissionsError"
        title="无法检查应用权限"
      />
      <template v-else-if="permissionsResult">
        <table v-if="permissionsResult.scopes.length" aria-label="应用权限" class="w-full text-sm">
          <thead>
            <tr class="border-b text-left text-muted-foreground">
              <th scope="col" class="pb-2 pr-4 font-medium">权限</th>
              <th scope="col" class="pb-2 font-medium">状态</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="scope in permissionsResult.scopes"
              :key="`${scope.scope_name}:${scope.scope_type ?? ''}`"
              class="border-b last:border-b-0"
            >
              <td class="py-2 pr-4 font-mono break-all">
                {{ scope.scope_name }}
                <span v-if="scope.scope_type" class="text-xs text-muted-foreground"
                  >({{ scope.scope_type }})</span
                >
              </td>
              <td
                class="py-2 whitespace-nowrap"
                :class="scope.grant_status === 2 && 'text-destructive'"
              >
                {{ scope.grant_status === 1 ? '已授权' : '未授权' }}
              </td>
            </tr>
          </tbody>
        </table>
        <p v-else role="status" class="text-sm text-muted-foreground">飞书未返回任何权限。</p>
      </template>
      <DialogFooter v-if="permissionsError && permissionsApp">
        <Button variant="outline" @click="checkPermissions(permissionsApp)">重新检查</Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
  <ActionDialog
    v-if="editable"
    v-model:open="appOpen"
    :title="appTarget ? '编辑飞书应用连接' : '创建飞书应用连接'"
    :description="
      appTarget?.app_id || '校验飞书凭据后保存应用，并签发有效期为 730 天（2 年）的执行令牌。'
    "
    :submit-label="appTarget ? '保存' : '登记并签发令牌'"
    :submit="save"
    @saved="saved"
  >
    <FieldControl
      v-if="!appTarget"
      v-model="form.app_id"
      name="app-id"
      label="飞书 App ID"
      :maxlength="128"
      required
    /><FieldControl
      v-model="form.display_name"
      name="app-name"
      label="应用名称"
      :maxlength="100"
      required
    />
    <FieldControl
      name="app-category"
      label="应用分类"
      hint="用于首页按分类统计 SQL 执行情况。"
      required
    >
      <template #default="{ id, invalid, describedBy }">
        <select
          :id="id"
          v-model="form.category"
          class="field-select"
          :aria-invalid="invalid"
          :aria-describedby="describedBy"
          required
        >
          <option v-for="category in categoryChoices" :key="category" :value="category">
            {{ category }}
          </option>
        </select>
      </template>
    </FieldControl>
    <p v-if="editable" class="-mt-2 text-xs text-muted-foreground">
      需要新增或重命名分类时，前往
      <RouterLink class="font-medium underline" :to="{ name: 'app-categories' }"
        >App 分类管理</RouterLink
      >。
    </p>
    <template v-if="appTarget"
      ><FieldControl name="app-status" label="查询状态"
        ><template #default="{ id }"
          ><select :id="id" v-model="form.status" class="field-select">
            <option v-for="state in statuses" :key="state" :value="state">
              {{ appStatuses[state] }}
            </option>
          </select></template
        ></FieldControl
      >
      <p v-if="form.status === 'revoked'" class="text-sm text-destructive">
        撤销应用后无法重新启用。
      </p>
    </template>
    <FieldControl
      v-model="appSecret"
      name="app-secret"
      label="飞书 App Secret"
      type="password"
      autocomplete="new-password"
      :maxlength="256"
      :required="!appTarget"
      :hint="
        appTarget
          ? '留空保留当前凭据，填写新值可更新。'
          : '凭据加密保存在网关，由网关在同步飞书身份时使用。'
      "
    />
    <fieldset class="grid gap-2 text-sm">
      <legend class="mb-2 font-medium">查询能力</legend>
      <label v-for="key in capabilities" :key="key" class="flex items-center gap-2">
        <input v-model="form.enabled_capabilities" type="checkbox" :value="key" />
        {{ appCapabilities[key] }}
      </label>
      <p v-if="!appTarget" class="text-xs text-muted-foreground">
        勾选的能力将随登记启用。留空可稍后启用。数据访问仍需为群或个人授权。
      </p>
    </fieldset>
    <p v-if="error" role="alert" class="text-sm text-destructive">{{ error }}</p>
  </ActionDialog>
  <ActionDialog
    v-if="editable"
    v-model:open="tokenOpen"
    title="签发执行令牌"
    description="令牌只绑定一个已登记的飞书应用，明文只会显示一次。"
    submit-label="签发"
    :submit="issueToken"
    @saved="tokenIssued"
  >
    <FieldControl
      v-model="tokenForm.name"
      name="token-name"
      label="令牌名称"
      :error="tokenErrors.name"
      required
    />
    <p class="text-sm">
      绑定应用 {{ tokenApp?.display_name }}（<code>{{ tokenApp?.app_id }}</code
      >）
    </p>
    <FieldControl
      v-model="tokenForm.expires_in_days"
      name="token-days"
      label="有效期（天）"
      type="number"
      :hint="`可设为 1–${limits.days} 天。`"
      :error="tokenErrors.expires_in_days"
      required
    />
  </ActionDialog>
  <ActionDialog
    v-if="editable"
    v-model:open="revokeOpen"
    title="撤销执行令牌"
    :description="`撤销 ${revoking?.name ?? '该令牌'} 后，Agent 将无法再使用此令牌发起新的执行。历史记录会保留。`"
    submit-label="确认撤销"
    destructive
    :submit="revokeToken"
    @saved="tokenRevoked"
  />
  <ActionDialog
    v-if="editable"
    v-model:open="deleteOpen"
    :title="deleting?.type === 'app' ? '删除飞书应用连接' : '删除执行令牌'"
    :description="
      deleting?.type === 'app'
        ? `删除 ${deleting.row.display_name} 会清除已保存的 App Secret，并立即停用该应用的所有网关令牌。`
        : `删除 ${deleting?.row.name ?? '该令牌'} 后，令牌立即失效并从列表移除，历史记录仍可查询。`
    "
    submit-label="确认删除"
    destructive
    :submit="deleteRecord"
    @saved="recordDeleted"
  />
  <Dialog
    :open="revealOpen"
    @update:open="
      (value) => {
        if (!value) forget()
      }
    "
    ><DialogContent class="sm:max-w-lg"
      ><DialogHeader
        ><DialogTitle>保存令牌明文</DialogTitle
        ><DialogDescription
          >关闭弹窗、刷新或离开此页面后，将无法再次查看此令牌。</DialogDescription
        ></DialogHeader
      ><Alert
        ><AlertDescription
          >仅向受信任的 Agent 交付。不要将令牌放入聊天、模型上下文或运行日志。</AlertDescription
        ></Alert
      ><code
        v-if="raw"
        ref="tokenText"
        class="select-all whitespace-pre-wrap break-all rounded-lg border bg-muted p-3 text-sm"
        data-testid="issued-token"
        >{{ raw }}</code
      >
      <p v-if="copyNotice" role="status" class="text-sm text-muted-foreground">{{ copyNotice }}</p>
      <DialogFooter
        ><Button variant="outline" @click="copy"><Copy aria-hidden="true" />复制令牌</Button
        ><Button @click="forget">完成并清除</Button></DialogFooter
      ></DialogContent
    ></Dialog
  >
</template>
