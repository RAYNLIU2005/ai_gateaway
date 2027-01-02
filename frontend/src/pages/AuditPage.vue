<script setup lang="ts">
import { computed } from 'vue'
import { ArrowUpRight } from '@lucide/vue'
import { RouterLink, useRoute } from 'vue-router'
import { Button } from '@/components/ui/button'
import DataTable, { type Column } from '@/components/DataTable.vue'
import DetailState from '@/components/DetailState.vue'
import PageTitle from '@/components/PageTitle.vue'
import RecordLink from '@/components/RecordLink.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import RequestFilter from '@/components/RequestFilter.vue'
import type { AuditEventSummary } from '@/lib/contracts'
import { actorDisplayName, actorTypeLabels, displayTime, show } from '@/lib/display'
import { auditActorLink } from '@/lib/record-links'
import { usePage } from '@/lib/use-page'
import { useRecordDetail } from '@/lib/use-record-detail'
import { useRequestFilter } from '@/lib/use-request-filter'

const route = useRoute()
const requestId = useRequestFilter()
const permissionHistory = computed(
  () => route.name === 'permission-history' || route.query.category === 'permissions',
)
const collection = computed(() => (permissionHistory.value ? 'permission-changes' : 'audit-events'))
const records = usePage(collection, {
  subjectSearch: () =>
    permissionHistory.value && typeof route.query.subject_id === 'string'
      ? route.query.subject_id
      : '',
  subjectType: () =>
    permissionHistory.value &&
    (route.query.subject_type === 'group' || route.query.subject_type === 'person')
      ? route.query.subject_type
      : undefined,
  filter: () => (permissionHistory.value ? '' : requestId.value),
})
const record = useRecordDetail(collection)
const { item: selected, isOpen, loading, fault } = record
const actorLabel = (row: AuditEventSummary) =>
  `${actorTypeLabels[row.actor_type] ?? actorTypeLabels.unknown} · ${actorDisplayName(row)}`
const columns: Column<AuditEventSummary>[] = [
  { key: 'created_at', title: '事件时间', value: (row) => displayTime(row.created_at) },
  { key: 'action', title: '行为', mono: true, value: (row) => row.action },
  { key: 'actor', title: '操作者' },
  { key: 'resource', title: '资源', value: (row) => show(row.resource) },
  { key: 'request_id', title: '请求 ID', mono: true, value: (row) => row.request_id },
  { key: 'id', title: '事件 ID', mono: true, value: (row) => row.id },
]
const fields = computed(() => {
  const row = selected.value
  return row
    ? [
        { label: '事件 ID', value: row.id },
        { label: '请求 ID', value: row.request_id },
        { label: '事件时间', value: displayTime(row.created_at) },
        { label: '操作者', value: actorLabel(row), to: auditActorLink(row) },
        { label: '行为', value: row.action },
        { label: '资源', value: row.resource },
        { label: '事件详情', value: row.details },
      ]
    : []
})
</script>

<template>
  <PageTitle
    eyebrow="审计中心"
    :title="permissionHistory ? '权限变更' : '操作审计'"
    description="查看管理操作、权限变更及其他非 SQL 执行事件。SQL 执行请前往「SQL 执行记录」。"
  />
  <nav class="flex flex-wrap gap-2" aria-label="审计记录类型">
    <Button as-child :variant="permissionHistory ? 'outline' : 'secondary'">
      <RouterLink
        :to="{ name: 'audit-events' }"
        :aria-current-value="permissionHistory ? 'false' : 'page'"
        >审计事件</RouterLink
      >
    </Button>
    <Button as-child :variant="permissionHistory ? 'secondary' : 'outline'">
      <RouterLink
        :to="{ name: 'permission-history' }"
        :aria-current-value="permissionHistory ? 'page' : 'false'"
        >权限变更</RouterLink
      >
    </Button>
  </nav>
  <RouterLink
    class="console-link"
    v-if="permissionHistory && route.query.subject_id"
    :to="{ name: 'permission-history' }"
    >当前仅显示可追溯至该主体的变更 · 查看全部</RouterLink
  >
  <RequestFilter v-if="!permissionHistory" v-model="requestId" />
  <DataTable
    :label="permissionHistory ? '权限变更事件' : '审计事件'"
    :empty="
      permissionHistory
        ? '权限变更发生后将显示在这里。'
        : requestId
          ? '没有找到关联事件，请核对完整请求 ID 或清除筛选。'
          : '管理操作和其他非 SQL 执行事件记录后将显示在这里。'
    "
    :source="records"
    :columns="columns"
    :item-key="(row) => row.id"
  >
    <template #cell="{ column, item }">
      <RecordLink
        v-if="column.key === 'actor'"
        :to="auditActorLink(item)"
        :text="actorLabel(item)"
      />
      <template v-else>{{ column.value?.(item) ?? '—' }}</template>
    </template>
    <template #actions="{ item }"
      ><Button
        size="sm"
        variant="ghost"
        :aria-label="`查看审计事件 ${item.id} 的详情`"
        @click="record.open(item.id)"
        >查看详情</Button
      ></template
    >
  </DataTable>
  <RecordSheet
    :open="isOpen"
    :title="permissionHistory ? '权限变更详情' : '审计事件详情'"
    description="查看服务端记录的事件元数据与脱敏详情。"
    :fields="fields"
    @update:open="(value) => !value && record.close()"
  >
    <DetailState :loading="loading" :error="fault" @retry="record.reload()" />
    <template #actions
      ><Button
        v-if="selected?.action === 'sql.original_read' && selected.request_id"
        variant="outline"
        as-child
        ><RouterLink :to="{ name: 'sql-requests', query: { request_id: selected.request_id } }"
          >查找关联 SQL 请求<ArrowUpRight aria-hidden="true" /></RouterLink></Button
    ></template>
  </RecordSheet>
</template>
