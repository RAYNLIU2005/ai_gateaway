<script setup lang="ts">
import { computed, reactive, ref, shallowRef } from 'vue'
import { useRoute } from 'vue-router'
import { Plus } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import RecordLink from '@/components/RecordLink.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { roleLabels, type Role } from '@/lib/access'
import { adminApi } from '@/lib/api'
import type { Administrator } from '@/lib/contracts'
import { displayTime } from '@/lib/display'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { limits, requiredFields, type FieldErrors } from '@/lib/validation'

const columns: Column<Administrator>[] = [
  { key: 'username', title: 'LDAP 账号', value: (row) => row.username },
  { key: 'role', title: '角色', value: (row) => roleLabels[row.role] ?? row.role },
  { key: 'enabled', title: '状态' },
  { key: 'created_at', title: '登记时间', value: (row) => displayTime(row.created_at) },
  { key: 'last_login_at', title: '最近登录', value: (row) => displayTime(row.last_login_at) },
  { key: 'id', title: '管理员 ID', mono: true, value: (row) => row.id },
  { key: 'updated_at', title: '更新时间', value: (row) => displayTime(row.updated_at) },
]
const route = useRoute()
const recordId = computed(() =>
  typeof route.query.record_id === 'string' ? route.query.record_id : undefined,
)
const records = usePage('administrators', { recordId })
const writable = computed(() => may('manageAdministrators'))
const open = ref(false)
const editing = shallowRef<Administrator | null>(null)
const form = reactive({ username: '', role: 'auditor' as Role, enabled: true })
const errors = ref<FieldErrors>({})
const notice = ref('')

function start(row: Administrator | null) {
  editing.value = row
  Object.assign(form, {
    username: row?.username ?? '',
    role: row?.role ?? 'auditor',
    enabled: row?.enabled ?? true,
  })
  errors.value = {}
  notice.value = ''
  open.value = true
}

async function save(signal: AbortSignal) {
  const row = editing.value
  errors.value = row
    ? {}
    : requiredFields({ username: [form.username, 'LDAP 账号', limits.username] })
  if (!Object.hasOwn(roleLabels, form.role)) errors.value.role = '请选择有效的后台角色。'
  if (Object.keys(errors.value).length) return false
  const { role, enabled, username } = form
  if (row)
    await session.change(
      (csrf) => adminApi.updateAdministrator(row.id, { role, enabled }, csrf, signal),
      signal,
      'manageAdministrators',
    )
  else
    await session.change(
      (csrf) => adminApi.createAdministrator({ username: username.trim(), role }, csrf, signal),
      signal,
      'manageAdministrators',
    )
}

function saved() {
  notice.value = editing.value ? '管理员设置已更新。' : '管理员已添加。'
  void records.reload()
}
</script>

<template>
  <PageTitle
    eyebrow="后台配置"
    title="管理员管理"
    description="登记目录用户，并设置其网关后台角色及启停状态。这里不会创建 LDAP 账号或修改目录密码。"
  >
    <template v-if="writable" #actions
      ><Button @click="start(null)"><Plus aria-hidden="true" />添加管理员</Button></template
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
    label="管理员"
    empty="尚未登记任何后台管理员。"
    :source="records"
    :columns="columns"
    :item-key="(row) => row.id"
  >
    <template v-if="recordId" #toolbar>
      <RecordLink :to="{ name: 'administrators', query: {} }" text="显示全部记录" />
    </template>
    <template #cell="{ column, item }"
      ><StatusBadge
        v-if="column.key === 'enabled'"
        :value="item.enabled ? 'enabled' : 'disabled'"
      /><template v-else>{{ column.value?.(item) ?? '—' }}</template></template
    >
    <template v-if="writable" #actions="{ item }"
      ><Button
        size="sm"
        variant="ghost"
        :aria-label="`编辑管理员 ${item.username}`"
        @click="start(item)"
        >编辑</Button
      ></template
    >
  </DataTable>
  <ActionDialog
    v-if="writable"
    v-model:open="open"
    :title="editing ? '编辑管理员' : '添加管理员'"
    :description="
      editing ? `调整 ${editing.username} 的后台角色或启用状态。` : '仅登记已有的 LDAP 目录账号。'
    "
    :submit-label="editing ? '保存设置' : '添加'"
    :submit="save"
    @saved="saved"
  >
    <FieldControl
      v-if="!editing"
      v-model="form.username"
      name="admin-username"
      label="LDAP 账号"
      :error="errors.username"
      required
    />
    <FieldControl name="admin-role" label="后台角色" :error="errors.role" required>
      <template #default="{ id, invalid, describedBy }"
        ><select
          :id="id"
          v-model="form.role"
          class="field-select"
          :aria-invalid="invalid"
          :aria-describedby="describedBy"
          required
        >
          <option v-for="(label, role) in roleLabels" :key="role" :value="role">{{ label }}</option>
        </select></template
      >
    </FieldControl>
    <div v-if="editing" class="flex items-center gap-2">
      <Checkbox id="admin-enabled" v-model="form.enabled" /><Label for="admin-enabled"
        >允许登录管理后台</Label
      >
    </div>
  </ActionDialog>
</template>
