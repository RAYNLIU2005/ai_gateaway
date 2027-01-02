<script setup lang="ts">
import { computed, watch } from 'vue'
import { ArrowUpRight } from '@lucide/vue'
import { RouterLink } from 'vue-router'
import { Button } from '@/components/ui/button'
import DataTable, { type Column } from '@/components/DataTable.vue'
import DetailState from '@/components/DetailState.vue'
import PageTitle from '@/components/PageTitle.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import SqlRequestFilter from '@/components/SqlRequestFilter.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import type { SqlRequestSummary } from '@/lib/contracts'
import { beijingDateRange, dashboardRanges } from '@/lib/dashboard'
import { displayTime, statusLabel } from '@/lib/display'
import { may } from '@/lib/session'
import { useSqlOriginal } from '@/lib/use-sql-original'
import { useSqlRequestFilter } from '@/lib/use-sql-request-filter'
import { usePage } from '@/lib/use-page'
import { useRecordDetail } from '@/lib/use-record-detail'

const reasons: Record<string, string> = {
  object_not_granted: '至少一个引用对象未获授权',
  unsupported_sql: '不符合只读 SQL 策略',
  query_timeout: '查询超时',
}
const diagnosis = (code: string | null) => (code ? (reasons[code] ?? code) : '请求摘要')
const filters = useSqlRequestFilter()
function periodIsSelected(days: number) {
  const range = beijingDateRange(days)
  return (
    Date.parse(filters.value.started_at ?? '') === Date.parse(range.started_at) &&
    Date.parse(filters.value.ended_at ?? '') === Date.parse(range.ended_at)
  )
}
function selectPeriod(days: number) {
  const bounds = periodIsSelected(days)
    ? { started_at: undefined, ended_at: undefined }
    : beijingDateRange(days)
  filters.value = { ...filters.value, ...bounds }
}
const applications = usePage('gateway-apps', { limit: 100 })
const records = usePage('sql-requests', {
  filter: () => filters.value.request_id,
  sqlRequestFilter: () => ({
    status: filters.value.status || undefined,
    started_at: filters.value.started_at || undefined,
    ended_at: filters.value.ended_at || undefined,
    object_ref: filters.value.object_ref || undefined,
    subject_key: filters.value.subject_key || undefined,
    sender_key: filters.value.sender_key || undefined,
    category: filters.value.category || undefined,

    app_id: filters.value.app_id || undefined,
    chat_type: filters.value.chat_type || undefined,
    error_code: filters.value.error_code || undefined,
  }),
})
const record = useRecordDetail('sql-requests')
watch(
  () => filters.value.request_id,
  (value) => {
    if (/^[0-9a-f]{32}$/.test(value)) record.open(value)
  },
  { immediate: true },
)
const { item: selected, isOpen, loading, fault } = record
const {
  text: originalText,
  error: originalError,
  loading: originalLoading,
  reveal,
  hide,
} = useSqlOriginal(computed(() => selected.value?.request_id))
const chatType = (value: string | null) =>
  value === 'group' ? '群聊' : ['p2p', 'person', 'private'].includes(value ?? '') ? '私聊' : value
const columns: Column<SqlRequestSummary>[] = [
  { key: 'created_at', title: '发生时间', value: (row) => displayTime(row.created_at) },
  {
    key: 'app_name',
    title: '执行应用',
    value: (row) => row.app_name || row.agent_name || '未登记应用',
  },
  {
    key: 'subject_name',
    title: '授权主体',
    value: (r) => r.subject_name || (r.subject_key ? '未登记' : '未记录'),
  },
  { key: 'sender_name', title: '触发用户', value: (row) => row.sender_name ?? null },
  { key: 'status', title: '状态' },
  {
    key: 'error_code',
    title: '原因',
    value: (row) => (row.error_code ? diagnosis(row.error_code) : '—'),
  },
  {
    key: 'elapsed_ms',
    title: '耗时',
    value: (row) => (row.elapsed_ms == null ? null : `${row.elapsed_ms} ms`),
  },
  { key: 'row_count', title: '返回行数', value: (row) => row.row_count },
]
const fields = computed(() => {
  const row = selected.value
  return row
    ? [
        { label: '请求 ID', value: row.request_id },
        { label: '状态', value: statusLabel(row.status) },
        { label: '发生时间', value: displayTime(row.created_at) },
        { label: '执行应用', value: row.app_name || row.agent_name },
        { label: 'App ID', value: row.app_id },
        { label: '主体（当前目录）', value: row.subject_name ?? null },
        { label: '主体 ID', value: row.subject_key ?? null },
        {
          label: '身份依据',
          value:
            row.identity_source === 'audit'
              ? '同请求审计补显'
              : row.identity_source === 'snapshot'
                ? '请求快照'
                : '未记录',
        },
        { label: '已记录对象', value: row.referenced_objects?.join('、') || '无可归属记录' },
        { label: '会话类型', value: chatType(row.chat_type) },
        { label: '飞书会话 ID', value: row.chat_id },
        { label: '发起人 Open ID', value: row.sender_open_id },
        { label: '触发人姓名', value: row.sender_name ?? null },
        { label: '触发人 Union ID', value: row.sender_union_id ?? null },
        { label: 'SQL 指纹', value: row.sql_fingerprint },
        { label: '错误码', value: row.error_code },
        { label: '返回行数', value: row.row_count },
        { label: '返回列数', value: row.column_count },
        { label: '结果截断', value: row.truncated == null ? null : row.truncated ? '是' : '否' },
        { label: '耗时（毫秒）', value: row.elapsed_ms },
      ]
    : []
})
</script>

<template>
  <PageTitle
    eyebrow="运行监控"
    title="SQL 执行记录"
    description="应用发起请求，群聊按群授权，私聊按个人授权。"
  >
    <template #actions>
      <div class="console-pill" role="group" aria-label="执行记录时间范围（北京时间）">
        <button
          v-for="option in dashboardRanges"
          :key="option.value"
          type="button"
          :aria-pressed="periodIsSelected(option.days)"
          @click="selectPeriod(option.days)"
        >
          {{ option.label }}
        </button>
      </div>
    </template>
  </PageTitle>
  <DataTable
    label="执行请求"
    :empty="
      Object.values(filters).some(Boolean)
        ? '没有符合筛选条件的执行请求，请调整或清除筛选。'
        : '可信应用发起执行后，处理记录将显示在这里。'
    "
    :source="records"
    :columns="columns"
    :item-key="(row) => row.request_id"
  >
    <template #filters
      ><SqlRequestFilter v-model="filters" :applications="applications.page.value?.items ?? []"
    /></template>
    <template #cell="{ column, item }"
      ><StatusBadge v-if="column.key === 'status'" :value="item.status" /><RouterLink
        v-else-if="column.key === 'app_name' && item.app_name && item.app_id"
        class="console-link"
        :to="{ name: 'gateway-apps', query: { app_id: item.app_id } }"
        >{{ item.app_name }}</RouterLink
      >
      <RouterLink
        v-else-if="column.key === 'subject_name' && item.subject_name && item.subject_key"
        class="console-link"
        :to="{
          name: 'feishu-subjects',
          query: {
            record_id: item.subject_key,
            subject_type: item.chat_type === 'group' ? 'group' : 'person',
          },
        }"
        >{{ item.subject_name }}</RouterLink
      >
      <template v-else>{{ column.value?.(item) ?? '—' }}</template></template
    >
    <template #actions="{ item }"
      ><Button
        size="sm"
        variant="ghost"
        :aria-label="`查看请求 ${item.request_id} 的详情`"
        @click="record.open(item.request_id)"
        >详情 →</Button
      ></template
    >
  </DataTable>
  <RecordSheet
    :open="isOpen"
    :title="selected ? `请求详情 · ${selected.request_id}` : '请求详情'"
    wide
    description="查看执行元数据、结果概要与 SQL 指纹。"
    :fields="fields"
    @update:open="(value) => !value && record.close()"
  >
    <DetailState :loading="loading" :error="fault" @retry="record.reload()" />
    <template #actions>
      <div v-if="selected" class="space-y-2 rounded-lg bg-accent p-3 text-sm">
        <strong>{{ statusLabel(selected.status) }} · {{ diagnosis(selected.error_code) }}</strong>
        <p v-if="selected.error_code">仅展示已记录的执行结果，当前授权可能已变化。</p>
        <div class="flex flex-wrap gap-3">
          <RouterLink
            v-if="selected.subject_key"
            class="console-link"
            :to="{
              name: 'feishu-subjects',
              query: {
                record_id: selected.subject_key,
                subject_type: selected.chat_type === 'group' ? 'group' : 'person',
              },
            }"
            >核对主体权限</RouterLink
          >
          <RouterLink
            v-if="selected.subject_key"
            class="console-link"
            :to="{
              name: 'approvals',
              query: {
                subject_id: selected.subject_key,
                subject_type: selected.chat_type === 'group' ? 'group' : 'person',
              },
            }"
            >关联审批</RouterLink
          >
          <RouterLink
            v-if="selected.app_id && selected.app_name"
            class="console-link"
            :to="{ name: 'gateway-apps', query: { app_id: selected.app_id } }"
            >应用详情</RouterLink
          >
        </div>
      </div>
      <section v-if="selected" class="space-y-2 rounded-lg border p-3 text-sm">
        <h3 class="font-medium">校验过程</h3>
        <p v-if="selected.error_code">
          已记录的错误码：<code>{{ selected.error_code }}</code>
        </p>
        <p class="text-muted-foreground">当前记录未提供逐步校验明细。</p>
      </section>
      <section
        v-if="selected && may('readSqlOriginal')"
        class="grid min-w-0 gap-2 rounded-lg border p-3"
      >
        <h3 class="text-sm font-medium">SQL 原文</h3>
        <p class="text-sm text-muted-foreground">保留 90 天。每次读取都会记入审计。</p>
        <Button
          v-if="originalText === null"
          variant="outline"
          :disabled="originalLoading"
          @click="reveal"
        >
          {{ originalLoading ? '读取中…' : '查看 SQL 原文' }}
        </Button>
        <template v-else>
          <pre
            class="max-h-80 overflow-auto whitespace-pre-wrap break-all rounded bg-muted p-3 text-sm"
            >{{ originalText }}</pre>
          <Button variant="outline" @click="hide">隐藏原文</Button>
        </template>
        <p v-if="originalError" role="alert" class="text-sm text-destructive">
          {{ originalError }}
        </p>
      </section>
      <Button v-if="selected" variant="outline" as-child
        ><RouterLink :to="{ name: 'audit-events', query: { request_id: selected.request_id } }"
          >查看原文读取审计<ArrowUpRight aria-hidden="true" /></RouterLink
      ></Button>
    </template>
  </RecordSheet>
</template>
