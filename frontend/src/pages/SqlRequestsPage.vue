<script setup lang="ts">
import { computed } from 'vue'
import { ArrowUpRight } from '@lucide/vue'
import { RouterLink } from 'vue-router'
import { Button } from '@/components/ui/button'
import DataTable, { type Column } from '@/components/DataTable.vue'
import DetailState from '@/components/DetailState.vue'
import PageTitle from '@/components/PageTitle.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import RequestFilter from '@/components/RequestFilter.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import type { SqlRequestSummary } from '@/lib/contracts'
import { displayTime, statusLabel } from '@/lib/display'
import { usePage } from '@/lib/use-page'
import { useRecordDetail } from '@/lib/use-record-detail'
import { useRequestFilter } from '@/lib/use-request-filter'

const requestId = useRequestFilter()
const records = usePage('sql-requests', { filter: requestId })
const record = useRecordDetail('sql-requests')
const { item: selected, isOpen, loading, fault } = record
const chatType = (value: string | null) =>
  value === 'group' ? '群聊' : ['p2p', 'person', 'private'].includes(value ?? '') ? '私聊' : value
const columns: Column<SqlRequestSummary>[] = [
  { key: 'created_at', title: '发生时间', value: (row) => displayTime(row.created_at) },
  { key: 'status', title: '状态' },
  { key: 'request_id', title: '请求 ID', mono: true, value: (row) => row.request_id },
  { key: 'agent_name', title: 'Agent', value: (row) => row.agent_name },
  { key: 'chat_type', title: '会话类型', value: (row) => chatType(row.chat_type) },
  { key: 'row_count', title: '返回行数', value: (row) => row.row_count },
  { key: 'elapsed_ms', title: '耗时（毫秒）', value: (row) => row.elapsed_ms },
  { key: 'error_code', title: '错误码', mono: true, value: (row) => row.error_code },
  { key: 'updated_at', title: '更新时间', value: (row) => displayTime(row.updated_at) },
]
const fields = computed(() => {
  const row = selected.value
  return row
    ? [
        { label: '请求 ID', value: row.request_id },
        { label: '状态', value: statusLabel(row.status) },
        { label: '发生时间（北京时间）', value: displayTime(row.created_at) },
        { label: 'Agent', value: row.agent_name },
        { label: '会话类型', value: chatType(row.chat_type) },
        { label: '飞书会话 ID', value: row.chat_id },
        { label: '发起人 Open ID', value: row.sender_open_id },
        { label: 'SQL 指纹', value: row.sql_fingerprint },
        { label: '错误码', value: row.error_code },
        { label: '返回行数', value: row.row_count },
        { label: '耗时（毫秒）', value: row.elapsed_ms },
        { label: '更新时间（北京时间）', value: displayTime(row.updated_at) },
      ]
    : []
})
</script>

<template>
  <PageTitle
    eyebrow="运行与审计"
    title="SQL 执行记录"
    description="追溯 Agent 提交的只读执行请求、处理结果及 SQL 指纹。本页不提供 SQL 原文、查询结果或执行入口。"
  />
  <RequestFilter v-model="requestId" />
  <DataTable
    label="执行请求"
    :empty="
      requestId
        ? '未匹配该请求 ID，请核对后重试或清除筛选。'
        : '可信 Agent 发起执行后，处理记录将显示在这里。'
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
    description="查看执行元数据与脱敏指纹。"
    :fields="fields"
    @update:open="(value) => !value && record.close()"
  >
    <DetailState :loading="loading" :error="fault" @retry="record.reload()" />
    <template #actions>
      <Button v-if="selected" variant="outline" as-child
        ><RouterLink :to="{ name: 'audit-events', query: { request_id: selected.request_id } }"
          >查看关联审计<ArrowUpRight aria-hidden="true" /></RouterLink
      ></Button>
    </template>
  </RecordSheet>
</template>
