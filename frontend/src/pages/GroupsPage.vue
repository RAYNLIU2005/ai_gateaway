<script setup lang="ts">
import { computed, reactive, ref, shallowRef } from 'vue'
import { Plus } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { adminApi } from '@/lib/api'
import type { Group } from '@/lib/contracts'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { limits, requiredFields, scopeErrors, type FieldErrors } from '@/lib/validation'

const columns: Column<Group>[] = [
  { key: 'name', title: '群名称', value: (row) => row.name },
  { key: 'enabled', title: '状态' },
  { key: 'app_id', title: '应用 ID', mono: true, value: (row) => row.app_id },
  { key: 'tenant_key', title: '租户标识', mono: true, value: (row) => row.tenant_key },
  { key: 'chat_id', title: '飞书群 ID', mono: true, value: (row) => row.chat_id },
  { key: 'id', title: '登记 ID', mono: true, value: (row) => row.id },
]
const records = usePage('groups')
const writable = computed(() => may('manageGroups'))
const open = ref(false)
const editing = shallowRef<Group | null>(null)
const form = reactive({ name: '', app_id: '', tenant_key: '', chat_id: '', enabled: false })
const errors = ref<FieldErrors>({})
const notice = ref('')

function start(row: Group | null) {
  editing.value = row
  Object.assign(
    form,
    row
      ? {
          name: row.name,
          app_id: row.app_id,
          tenant_key: row.tenant_key,
          chat_id: row.chat_id,
          enabled: row.enabled,
        }
      : { name: '', app_id: '', tenant_key: '', chat_id: '', enabled: false },
  )
  errors.value = {}
  notice.value = ''
  open.value = true
}

async function save(signal: AbortSignal) {
  const row = editing.value
  const { name, app_id, tenant_key, chat_id, enabled } = form
  errors.value = {
    ...requiredFields({ name: [name, '群名称', limits.name] }),
    ...(!row
      ? scopeErrors({
          app_id: [app_id, '应用 ID'],
          tenant_key: [tenant_key, '租户标识'],
          chat_id: [chat_id, '飞书群 ID'],
        })
      : {}),
  }
  if (Object.keys(errors.value).length) return false
  if (row)
    await session.change(
      (csrf) => adminApi.updateGroup(row.id, { name: name.trim(), enabled }, csrf, signal),
      signal,
      'manageGroups',
    )
  else
    await session.change(
      (csrf) =>
        adminApi.createGroup(
          {
            name: name.trim(),
            app_id: app_id.trim(),
            tenant_key: tenant_key.trim(),
            chat_id: chat_id.trim(),
            enabled,
          },
          csrf,
          signal,
        ),
      signal,
      'manageGroups',
    )
}
function saved() {
  notice.value = editing.value ? '群设置已更新。' : '飞书群已登记。'
  void records.reload()
}
</script>

<template>
  <PageTitle
    eyebrow="权限与审批"
    title="飞书群管理"
    description="登记可信 Agent 提供的飞书群标识。群启用与对象授权相互独立；登记或启用群不会直接授予访问权限。"
  >
    <template v-if="writable" #actions
      ><Button @click="start(null)"><Plus aria-hidden="true" />登记飞书群</Button></template
    >
  </PageTitle>
  <p
    v-if="notice"
    role="status"
    class="rounded-lg border bg-accent px-4 py-3 text-sm text-accent-foreground"
  >
    {{ notice }}
  </p>
  <DataTable
    label="已登记的群"
    empty="可先登记新群，再为该群申请对象权限。"
    :source="records"
    :columns="columns"
    :item-key="(row) => row.id"
  >
    <template #cell="{ column, item }"
      ><StatusBadge
        v-if="column.key === 'enabled'"
        :value="item.enabled ? 'enabled' : 'disabled'"
      /><template v-else>{{ column.value?.(item) ?? '—' }}</template></template
    >
    <template v-if="writable" #actions="{ item }"
      ><Button size="sm" variant="ghost" :aria-label="`编辑群 ${item.name}`" @click="start(item)"
        >编辑</Button
      ></template
    >
  </DataTable>
  <ActionDialog
    v-if="writable"
    v-model:open="open"
    :title="editing ? '编辑飞书群' : '登记飞书群'"
    :description="
      editing
        ? `群 ID：${editing.chat_id}。登记范围不可修改。`
        : '首次登记默认停用，可先为停用群预设授权申请。'
    "
    :submit-label="editing ? '保存设置' : '登记'"
    :submit="save"
    @saved="saved"
  >
    <FieldControl
      v-model="form.name"
      name="group-name"
      label="群名称"
      :error="errors.name"
      required
    />
    <div v-if="!editing" class="grid gap-4 sm:grid-cols-2">
      <FieldControl
        v-model="form.app_id"
        name="group-app"
        label="应用 ID"
        :error="errors.app_id"
        required
      />
      <FieldControl
        v-model="form.tenant_key"
        name="group-tenant"
        label="租户标识"
        :error="errors.tenant_key"
        required
      />
      <FieldControl
        v-model="form.chat_id"
        name="group-chat"
        label="飞书群 ID"
        :error="errors.chat_id"
        required
      />
    </div>
    <div class="flex items-center gap-2">
      <Checkbox id="group-enabled" v-model="form.enabled" /><Label for="group-enabled"
        >启用群</Label
      >
    </div>
  </ActionDialog>
</template>
