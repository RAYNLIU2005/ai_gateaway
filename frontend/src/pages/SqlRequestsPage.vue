<script setup lang="ts">
import { computed } from 'vue'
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
import { displayTime, statusLabel } from '@/lib/display'
import { may } from '@/lib/session'
import { useSqlOriginal } from '@/lib/use-sql-original'
import { useSqlRequestFilter } from '@/lib/use-sql-request-filter'
import { usePage } from '@/lib/use-page'
import { useRecordDetail } from '@/lib/use-record-detail'

const filters = useSqlRequestFilter()
const applications = usePage('gateway-apps', { limit: 100 })
const records = usePage('sql-requests', {
  filter: () => filters.value.request_id,
  sqlRequestFilter: () => ({
    app_id: filters.value.app_id || undefined,
    chat_type: filters.value.chat_type || undefined,
    error_code: filters.value.error_code || undefined,
  }),
})
const record = useRecordDetail('sql-requests')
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
  { key: 'status', title: '状态' },
  { key: 'request_id', title: '请求 ID', mono: true, value: (row) => row.request_id },
  { key: 'app_name', title: '应用', value: (row) => row.app_name },
  { key: 'sender_name', title: '触发人', value: (row) => row.sender_name ?? null },
  { key: 'chat_type', title: '会话类型', value: (row) => chatType(row.chat_type) },
  { key: 'row_count', title: '返回行数', value: (row) => row.row_count },
  { key: 'elapsed_ms', title: '耗时（毫秒）', value: (row) => row.elapsed_ms },
  { key: 'error_code', title: '错误码', mono: true, value: (row) => row.error_code },
]
const fields = computed(() => {
  const row = selected.value
  return row
    ? [
        { label: '请求 ID', value: row.request_id },
        { label: '状态', value: statusLabel(row.status) },
        { label: '发生时间', value: displayTime(row.created_at) },
        { label: '应用', value: row.app_name },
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
    eyebrow="运行与审计"
    title="SQL 执行记录"
    description="追溯应用提交的只读执行请求和结果概要。本页不保存或展示结果行。"
  />
  <SqlRequestFilter v-model="filters" :applications="applications.page.value?.items ?? []" />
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
    <template #cell="{ column, item }"
      ><StatusBadge v-if="column.key === 'status'" :value="item.status" /><template v-else>{{
        column.value?.(item) ?? '—'
      }}</template></template
    >
    <template #actions="{ item }"
      ><Button
        size="sm"
        variant="ghost"
        :aria-label="`查看请求 ${item.request_id} 的详情`"
        @click="record.open(item.request_id)"
        >查看详情</Button
      ></template
    >
  </DataTable>
  <RecordSheet
    :open="isOpen"
    title="SQL 请求详情"
    description="查看执行元数据、结果概要与 SQL 指纹。"
    :fields="fields"
    @update:open="(value) => !value && record.close()"
  >
    <DetailState :loading="loading" :error="fault" @retry="record.reload()" />
    <template #actions>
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
