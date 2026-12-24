<script setup lang="ts">
import { computed, ref, shallowRef } from 'vue'
import { ArrowUpRight, Plus } from '@lucide/vue'
import { RouterLink } from 'vue-router'
import { Button } from '@/components/ui/button'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import PageTitle from '@/components/PageTitle.vue'
import RecordLink from '@/components/RecordLink.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { adminApi } from '@/lib/api'
import type { Permission } from '@/lib/contracts'
import {
  displayTime,
  grantSourceLabel,
  registeredSubjectDisplayName,
  subjectLabels,
  subjectName,
} from '@/lib/display'
import { permissionSubjectLink } from '@/lib/record-links'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { objectLabel } from '@/lib/validation'

const records = usePage('permissions')
const canApply = computed(() => may('applyGrant'))
const canRevoke = computed(() => may('revokeGrant'))
const selected = shallowRef<Permission | null>(null)
const revoking = shallowRef<Permission | null>(null)
const open = ref(false)
const revokeOpen = ref(false)
const notice = ref('')
const columns: Column<Permission>[] = [
  { key: 'subject_type', title: '主体类型', value: (row) => subjectLabels[row.subject_type] },
  { key: 'subject_name', title: '主体名称' },
  { key: 'object_name', title: '授权对象', mono: true, value: objectLabel },
  { key: 'status', title: '状态' },
  {
    key: 'approval_id',
    title: '授权来源',
    mono: true,
    value: grantSourceLabel,
  },
  { key: 'created_at', title: '授权时间', value: (row) => displayTime(row.created_at) },
  { key: 'updated_at', title: '更新时间', value: (row) => displayTime(row.updated_at) },
]
const fields = computed(() => {
  const row = selected.value
  return row
    ? [
        { label: '授权 ID', value: row.id },
        { label: '主体类型', value: subjectLabels[row.subject_type] },
        {
          label: '主体名称',
          value: registeredSubjectDisplayName(row),
          to: permissionSubjectLink(row),
        },
        { label: '应用 ID', value: row.app_id },
        { label: '主体 ID', value: row.subject_id },
        { label: 'Schema', value: row.schema },
        { label: '对象名', value: row.object_name },
        { label: '授权来源', value: grantSourceLabel(row) },
        { label: '规则 ID', value: row.regex_rule_ids?.join('、') },
        { label: '排除自动授权', value: row.automatic_excluded ? '是' : '否' },
        { label: '授权时间', value: displayTime(row.created_at) },
        { label: '撤销时间', value: displayTime(row.revoked_at) },
        { label: '更新时间', value: displayTime(row.updated_at) },
      ]
    : []
})
function view(row: Permission) {
  selected.value = row
  open.value = true
}
function startRevoke(row: Permission) {
  notice.value = ''
  revoking.value = row
  revokeOpen.value = true
}
async function revoke(signal: AbortSignal) {
  const row = revoking.value
  if (!row) return false
  await session.change((csrf) => adminApi.revokeGrant(row.id, csrf, signal), signal, 'revokeGrant')
}
function revoked() {
  revoking.value = null
  notice.value = '对象权限已撤销。'
  void records.reload()
}
</script>

<template>
  <PageTitle
    eyebrow="权限与审批"
    title="权限记录"
    description="查看群或私聊用户的对象授权及审批、直接授权或规则来源。群聊仅使用群授权，私聊仅使用个人授权。"
  >
    <template #actions>
      <Button variant="outline" as-child
        ><RouterLink :to="{ name: 'audit-events', query: { category: 'permissions' } }"
          >查看权限变更</RouterLink
        ></Button
      >
      <Button v-if="canApply" as-child
        ><RouterLink :to="{ name: 'approvals', query: { apply: '1' } }"
          ><Plus aria-hidden="true" />发起授权申请</RouterLink
        ></Button
      >
    </template>
  </PageTitle>
  <p
    v-if="notice"
    role="status"
    class="rounded-lg border bg-accent px-4 py-3 text-sm text-accent-foreground"
  >
    {{ notice }}
  </p>
  <DataTable
    label="对象授权"
    empty="尚无授权记录。授权申请获批后会生成授权记录。"
    :source="records"
    :columns="columns"
    :item-key="(row) => row.id"
  >
    <template #cell="{ column, item }">
      <StatusBadge v-if="column.key === 'status'" :value="item.revoked_at ? 'revoked' : 'active'" />
      <RecordLink
        v-else-if="column.key === 'subject_name'"
        :to="permissionSubjectLink(item)"
        :text="registeredSubjectDisplayName(item)"
      />
      <template v-else>{{ column.value?.(item) ?? '—' }}</template>
    </template>
    <template #actions="{ item }">
      <Button
        size="sm"
        variant="ghost"
        :aria-label="`查看授权 ${item.id} 的详情`"
        @click="view(item)"
        >查看详情</Button
      >
      <Button
        v-if="canRevoke && !item.revoked_at"
        size="sm"
        variant="ghost"
        class="text-destructive"
        :aria-label="`撤销授权 ${item.id}`"
        @click="startRevoke(item)"
        >撤销</Button
      >
    </template>
  </DataTable>
  <RecordSheet
    v-model:open="open"
    title="对象授权详情"
    description="查看只读授权元数据、主体范围和来源。"
    :fields="fields"
  >
    <template #actions
      ><Button v-if="selected?.approval_id != null" variant="outline" as-child
        ><RouterLink
          :to="{ name: 'approvals', query: { approval_id: String(selected.approval_id) } }"
          >查看来源审批<ArrowUpRight aria-hidden="true" /></RouterLink></Button
    ></template>
  </RecordSheet>
  <ActionDialog
    v-if="canRevoke"
    v-model:open="revokeOpen"
    title="撤销对象权限"
    :description="
      revoking
        ? `撤销 ${subjectName(revoking)} 对 ${objectLabel(revoking)} 的授权。后续执行会按新的权限检查；历史审批记录保留。`
        : '撤销后不再使用此授权。'
    "
    submit-label="确认撤销"
    destructive
    :submit="revoke"
    @saved="revoked"
  />
</template>
