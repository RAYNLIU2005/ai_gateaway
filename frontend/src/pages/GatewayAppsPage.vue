<script setup lang="ts">
import { computed, reactive, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { Plus } from '@lucide/vue'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import { Button } from '@/components/ui/button'
import { adminApi } from '@/lib/api'
import {
  appCapabilities,
  appStatuses,
  type AppCapability,
  type AppStatus,
  type GatewayApp,
} from '@/lib/contracts'
import { displayTime } from '@/lib/display'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'

const apps = usePage('gateway-apps')
const editable = computed(() => may('manageTokens'))
const open = ref(false)
const target = shallowRef<GatewayApp>()
const notice = ref('')
const error = ref('')
const form = reactive({
  app_id: '',
  display_name: '',
  status: 'pending' as AppStatus,
  enabled_capabilities: [] as AppCapability[],
})
const capabilities = Object.keys(appCapabilities) as AppCapability[]
const statuses: AppStatus[] = ['pending', 'enabled', 'disabled', 'revoked']
const columns: Column<GatewayApp>[] = [
  { key: 'display_name', title: '应用名称', value: (app) => app.display_name },
  { key: 'app_id', title: 'App ID', mono: true, value: (app) => app.app_id },
  { key: 'status', title: '查询状态', value: (app) => appStatuses[app.status] },
  {
    key: 'enabled_capabilities',
    title: '能力',
    value: (app) => app.enabled_capabilities.map((key) => appCapabilities[key]).join('、') || '—',
  },
  { key: 'active_tokens', title: '有效令牌', value: (app) => String(app.active_tokens) },
  { key: 'subject_count', title: '授权主体', value: (app) => String(app.subject_count) },
  { key: 'object_grant_count', title: '对象授权', value: (app) => String(app.object_grant_count) },
  { key: 'last_call_at', title: '最近 SQL 调用', value: (app) => displayTime(app.last_call_at) },
]
function start(app?: GatewayApp) {
  target.value = app
  Object.assign(
    form,
    app
      ? { ...app, enabled_capabilities: [...app.enabled_capabilities] }
      : { app_id: '', display_name: '', status: 'pending', enabled_capabilities: [] },
  )
  error.value = ''
  notice.value = ''
  open.value = true
}
async function save(signal: AbortSignal) {
  const { app_id, display_name, status, enabled_capabilities } = form
  error.value = ''
  if (!display_name.trim()) error.value = '请填写应用名称。'
  else if (!target.value && !/^cli_[A-Za-z0-9_-]{1,124}$/.test(app_id.trim()))
    error.value = '请填写有效的飞书 App ID。'
  else if (target.value && status === 'enabled' && !enabled_capabilities.length)
    error.value = '请至少启用一项查询能力。'
  if (error.value) return false
  const app = target.value
  await session.change(
    (csrf) =>
      app
        ? adminApi.updateApp(
            app.app_id,
            { display_name: display_name.trim(), status, enabled_capabilities },
            csrf,
            signal,
          )
        : adminApi.registerApp(
            { app_id: app_id.trim(), display_name: display_name.trim() },
            csrf,
            signal,
          ),
    signal,
    'manageTokens',
  )
}
function saved() {
  notice.value = target.value ? '应用状态已保存。' : '应用已登记，可以编辑启用状态。'
  void apps.reload()
}
</script>

<template>
  <PageTitle eyebrow="后台配置" title="飞书应用" description="登记应用、管理查询状态和能力。">
    <template #actions>
      <Button as-child variant="outline"
        ><RouterLink :to="{ name: 'execution-tokens' }">执行令牌</RouterLink></Button
      >
      <Button v-if="editable" @click="start()"><Plus aria-hidden="true" />登记应用</Button>
    </template>
  </PageTitle>
  <p v-if="notice" role="status" class="rounded-lg border bg-accent p-3 text-sm">{{ notice }}</p>
  <DataTable
    label="飞书应用"
    empty="尚无已登记的应用。"
    :source="apps"
    :columns="columns"
    :item-key="(row) => row.app_id"
  >
    <template v-if="editable" #actions="{ item }">
      <Button
        v-if="item.status !== 'revoked'"
        variant="outline"
        size="sm"
        :aria-label="`编辑应用 ${item.display_name}`"
        @click="start(item)"
        >编辑</Button
      >
    </template>
  </DataTable>
  <ActionDialog
    v-if="editable"
    v-model:open="open"
    :title="target ? '编辑飞书应用' : '登记飞书应用'"
    :description="target?.app_id || '应用在登记后进入待启用状态。'"
    submit-label="保存"
    :submit="save"
    @saved="saved"
  >
    <FieldControl
      v-if="!target"
      v-model="form.app_id"
      name="app-id"
      label="飞书 App ID"
      :maxlength="128"
      required
    />
    <FieldControl
      v-model="form.display_name"
      name="app-name"
      label="应用名称"
      :maxlength="100"
      required
    />
    <template v-if="target">
      <FieldControl name="app-status" label="查询状态">
        <template #default="{ id }"
          ><select :id="id" v-model="form.status" class="field-select">
            <option v-for="state in statuses" :key="state" :value="state">
              {{ appStatuses[state] }}
            </option>
          </select></template
        >
      </FieldControl>
      <p v-if="form.status === 'revoked'" class="text-sm text-destructive">
        撤销应用后无法重新启用。
      </p>
      <fieldset class="grid gap-2 text-sm">
        <legend class="mb-2 font-medium">查询能力</legend>
        <label v-for="key in capabilities" :key="key" class="flex items-center gap-2"
          ><input v-model="form.enabled_capabilities" type="checkbox" :value="key" />{{
            appCapabilities[key]
          }}</label
        >
      </fieldset>
    </template>
    <p v-if="error" role="alert" class="text-sm text-destructive">{{ error }}</p>
  </ActionDialog>
</template>
