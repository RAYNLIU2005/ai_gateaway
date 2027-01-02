<script setup lang="ts">
import { computed, ref, shallowRef } from 'vue'
import { ArrowUpRight, Plus, Search } from '@lucide/vue'
import { RouterLink } from 'vue-router'
import { Button } from '@/components/ui/button'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import RecordLink from '@/components/RecordLink.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { adminApi } from '@/lib/api'
import type {
  Collections,
  Permission,
  PermissionFilter,
  PermissionSource,
  PermissionStatus,
  SubjectType,
} from '@/lib/contracts'
import {
  displayTime,
  grantSourceLabel,
  regexRuleStatus,
  registeredSubjectDisplayName,
  subjectLabels,
  subjectName,
} from '@/lib/display'
import { permissionSubjectLink } from '@/lib/record-links'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { objectLabel } from '@/lib/validation'

const subjectKeyword = ref('')
const subjectType = ref<SubjectType | ''>('')
const permissionView = ref<'active' | 'sources' | 'rules'>('active')
const status = ref<PermissionStatus | ''>('')
const source = ref<PermissionSource | ''>('')
const filters = shallowRef<PermissionFilter>({ status: 'active' })
const hasFilters = computed(
  () =>
    !!(
      filters.value.subject_search ||
      filters.value.subject_type ||
      filters.value.source ||
      (permissionView.value === 'sources' && filters.value.status)
    ),
)
const records = usePage('permissions', {
  enabled: () => permissionView.value !== 'rules',
  permissionFilter: () => filters.value,
})
const rules = usePage('regex-grant-rules', { enabled: () => permissionView.value === 'rules' })
const ruleColumns: Column<Collections['regex-grant-rules']>[] = [
  { key: 'subject_name', title: '授权主体' },
  { key: 'schema', title: 'Schema', mono: true, value: (row) => row.schema },
  {
    key: 'pattern',
    title: '匹配表达式',
    mono: true,
    value: (row) => row.active_pattern ?? row.approved_pattern ?? row.requested_pattern,
  },
  { key: 'status', title: '状态', value: regexRuleStatus },
]
const canApply = computed(() => may('applyGrant'))
const canRevoke = computed(() => may('revokeGrant'))
const selected = shallowRef<Permission | null>(null)
const revoking = shallowRef<Permission | null>(null)
const open = ref(false)
const revokeOpen = ref(false)
const notice = ref('')
const statusLabels: Record<PermissionStatus, string> = {
  active: '有效',
  revoked: '已撤销',
}
const sourceLabels: Record<PermissionSource, string> = {
  direct: '直接授权',
  approval: '审批授权',
  regex: '正则规则',
}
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
function selectView(value: typeof permissionView.value) {
  permissionView.value = value
  status.value = ''
  search()
}
function search() {
  filters.value = {
    subject_search: subjectKeyword.value.trim() || undefined,
    subject_type: subjectType.value || undefined,
    status: permissionView.value === 'active' ? 'active' : status.value || undefined,
    source: source.value || undefined,
  }
}
function clear() {
  subjectKeyword.value = ''
  subjectType.value = ''
  status.value = ''
  source.value = ''
  search()
}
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
        { label: '主体 ID', value: row.subject_id },
        { label: 'Schema', value: row.schema },
        { label: '对象名', value: row.object_name },
        { label: '授权来源', value: grantSourceLabel(row) },
        { label: '规则 ID', value: row.regex_rule_ids?.join('、') },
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
const directOnly = ref(false)
function startRevoke(row: Permission, only = false) {
  directOnly.value = only
  notice.value = ''
  revoking.value = row
  revokeOpen.value = true
}
const revokeDescription = computed(() => {
  const row = revoking.value
  if (!row) return '撤销后不再使用此授权。'
  if (directOnly.value)
    return (
      '仅移除直接来源。仍保留 ' +
      row.regex_rule_ids.length +
      ' 个正则来源，当前对象授权不会失效。来源变化时需重新核对。'
    )
  const resync = row.regex_rule_ids.length
    ? '仍生效的正则规则可能在下一次成功目录同步时重新授权。'
    : ''
  return `当前来源：${grantSourceLabel(row)}。整条撤销 ${subjectName(row)} 对 ${objectLabel(row)} 的授权。${resync}后续执行会按新的权限检查；历史记录保留。`
})
async function revoke(signal: AbortSignal) {
  const row = revoking.value
  if (!row) return false
  if (directOnly.value) {
    if (!row.updated_at) return false
    const version = row.updated_at
    await session.change(
      (csrf) => adminApi.removeDirect(row.id, version, csrf, signal),
      signal,
      'revokeGrant',
    )
    return
  }
  await session.change((csrf) => adminApi.revokeGrant(row.id, csrf, signal), signal, 'revokeGrant')
}
function revoked() {
  revoking.value = null
  notice.value = directOnly.value ? '直接来源已移除，正则来源保留。' : '对象权限已撤销。'
  void records.reload()
}
</script>

<template>
  <PageTitle
    eyebrow="访问管理"
    title="权限管理"
    description="查看群或私聊用户的对象授权及审批、直接授权或规则来源。群聊仅使用群授权，私聊仅使用个人授权。"
  >
    <template #actions>
      <Button variant="outline" as-child
        ><RouterLink :to="{ name: 'permission-history' }">查看权限变更</RouterLink></Button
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
  <nav class="console-tabs" aria-label="权限视图">
    <Button
      v-for="(label, key) in {
        active: '有效权限',
        sources: '授权来源',
        rules: '正则规则',
      } as const"
      :key="key"
      :aria-pressed="permissionView === key"
      variant="ghost"
      @click="selectView(key)"
      >{{ label }}</Button
    >
  </nav>
  <DataTable
    v-if="permissionView === 'rules'"
    label="正则规则"
    empty="尚无正则授权规则。"
    :source="rules"
    :columns="ruleColumns"
    :item-key="(row) => row.id"
  >
    <template #cell="{ column, item }">
      <RecordLink
        v-if="column.key === 'subject_name'"
        :to="permissionSubjectLink(item)"
        :text="registeredSubjectDisplayName(item)"
      />
      <template v-else>{{ column.value?.(item) ?? '—' }}</template>
    </template>
  </DataTable>
  <form
    v-if="permissionView !== 'rules'"
    class="data-panel grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)_auto] lg:items-end"
    role="search"
    aria-label="权限记录筛选"
    @submit.prevent="search"
  >
    <FieldControl
      v-model="subjectKeyword"
      name="permission-subject"
      label="主体"
      type="search"
      placeholder="主体名称或 ID"
      autocomplete="off"
      :maxlength="128"
    />
    <label class="flex flex-col gap-2 text-sm font-medium">
      主体类型
      <select v-model="subjectType" name="permission-subject-type" class="field-select">
        <option value="">全部主体类型</option>
        <option value="person">私聊用户</option>
        <option value="group">飞书群</option>
      </select>
    </label>
    <label v-if="permissionView === 'sources'" class="flex flex-col gap-2 text-sm font-medium">
      状态
      <select v-model="status" name="permission-status" class="field-select">
        <option value="">全部状态</option>
        <option v-for="(label, value) in statusLabels" :key="value" :value="value">
          {{ label }}
        </option>
      </select>
    </label>
    <label class="flex flex-col gap-2 text-sm font-medium">
      授权来源
      <select v-model="source" name="permission-source" class="field-select">
        <option value="">全部来源</option>
        <option v-for="(label, value) in sourceLabels" :key="value" :value="value">
          {{ label }}
        </option>
      </select>
    </label>
    <div class="flex flex-wrap items-center gap-2">
      <Button type="submit" variant="outline"><Search aria-hidden="true" />筛选</Button>
      <Button
        type="button"
        variant="ghost"
        :disabled="!subjectKeyword && !subjectType && !status && !source && !hasFilters"
        @click="clear"
        >清除筛选</Button
      >
    </div>
  </form>
  <DataTable
    v-if="permissionView !== 'rules'"
    :label="permissionView === 'active' ? '有效对象权限' : '授权来源'"
    :empty="
      hasFilters ? '没有符合筛选条件的授权记录。' : '尚无授权记录。授权申请获批后会生成授权记录。'
    "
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
        v-if="
          canRevoke &&
          !item.revoked_at &&
          item.manual_source &&
          !item.approval_id &&
          item.regex_rule_ids?.length &&
          item.updated_at
        "
        variant="outline"
        size="sm"
        @click="startRevoke(item, true)"
        >移除直接来源</Button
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
    :title="directOnly ? '移除直接来源' : '撤销对象权限'"
    :description="revokeDescription"
    :submit-label="directOnly ? '确认移除' : '确认撤销'"
    destructive
    :submit="revoke"
    @saved="revoked"
  />
</template>
