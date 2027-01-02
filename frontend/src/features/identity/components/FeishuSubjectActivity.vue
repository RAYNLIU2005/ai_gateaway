<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import DataTable, { type Column } from '@/components/DataTable.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import type {
  ApprovalSummary,
  AuditEventSummary,
  FeishuSubject,
  RegexApprovalSummary,
  SqlRequestSummary,
} from '@/lib/contracts'
import { beijingDateRange } from '@/features/analytics/dashboard'
import {
  actorDisplayName,
  approvalSourceLabel,
  displayTime,
  oaStatusLabel,
  statusLabel,
  show,
} from '@/lib/display'
import { usePage } from '@/lib/use-page'

const props = defineProps<{
  subject: FeishuSubject
  tab: 'overview' | 'requests' | 'approvals' | 'history'
}>()
const scope = {
  subjectSearch: () => props.subject.subject_id,
  subjectType: () => props.subject.subject_type,
}
const subjectQuery = computed(() => ({
  subject_id: props.subject.subject_id,
  subject_type: props.subject.subject_type,
}))
const requestQuery = computed(() => ({
  ...beijingDateRange(7),
  subject_key: props.subject.subject_id,
  chat_type: props.subject.subject_type === 'group' ? ('group' as const) : ('p2p' as const),
}))
const overview = computed(() => props.tab === 'overview')
const limit = () => (overview.value ? 5 : 20)
const requests = usePage('sql-requests', {
  limit,
  enabled: () => overview.value || props.tab === 'requests',
  sqlRequestFilter: requestQuery,
})
const approvals = usePage('approvals', {
  ...scope,
  limit,
  enabled: () => overview.value || props.tab === 'approvals',
})
const regexApprovals = usePage('regex-approvals', {
  ...scope,
  limit,
  enabled: () => props.tab === 'approvals',
})
const history = usePage('permission-changes', { ...scope, enabled: () => props.tab === 'history' })
const requestColumns: Column<SqlRequestSummary>[] = [
  { key: 'time', title: '时间', value: (row) => displayTime(row.created_at) },
  { key: 'app', title: '执行应用', value: (row) => row.app_name || row.agent_name },
  { key: 'subject', title: '授权主体', value: (row) => row.subject_name },
  { key: 'sender', title: '触发用户', value: (row) => row.sender_name },
  { key: 'status', title: '状态' },
  { key: 'reason', title: '原因', value: (row) => row.error_code },
  {
    key: 'duration',
    title: '耗时',
    value: (row) => (row.elapsed_ms == null ? null : `${row.elapsed_ms} ms`),
  },
]
const approvalColumns: Column<ApprovalSummary>[] = [
  { key: 'id', title: '申请编号', mono: true, value: (row) => row.id },
  { key: 'source', title: '来源', value: approvalSourceLabel },
  {
    key: 'status',
    title: '状态',
    value: (row) => (row.oa_status ? oaStatusLabel(row.oa_status) : statusLabel(row.status)),
  },
]
const regexColumns: Column<RegexApprovalSummary>[] = [
  { key: 'id', title: '申请编号', mono: true, value: (row) => row.id },
  { key: 'schema', title: 'Schema', mono: true, value: (row) => row.schema },
  { key: 'pattern', title: '匹配表达式', mono: true, value: (row) => row.pattern },
  { key: 'status', title: '状态', value: (row) => oaStatusLabel(row.status) },
]
const historyColumns: Column<AuditEventSummary>[] = [
  { key: 'time', title: '时间', value: (row) => displayTime(row.created_at) },
  { key: 'actor', title: '操作者', value: actorDisplayName },
  { key: 'action', title: '动作', value: (row) => row.action },
  { key: 'resource', title: '资源', value: (row) => show(row.resource) },
]
</script>

<template>
  <div class="space-y-4">
    <div v-if="overview" class="console-detail-pair">
      <section class="console-panel space-y-4">
        <h2 class="text-base font-semibold">身份与权限</h2>
        <dl class="console-detail-fields">
          <dt>授权范围</dt>
          <dd>{{ subject.subject_type === 'group' ? '仅本群会话' : '仅个人私聊' }}</dd>
          <dt>有效对象</dt>
          <dd>{{ subject.active_objects ?? '—' }}</dd>
          <dt>授权来源数</dt>
          <dd>{{ subject.grant_sources ?? '—' }}</dd>
          <dt>近 7 天请求</dt>
          <dd>{{ requests.page.value?.total ?? '—' }}</dd>
          <dt>最近请求</dt>
          <dd>{{ displayTime(subject.last_request_at) }}</dd>
        </dl>
        <RouterLink
          class="console-link"
          :to="{
            query: {
              record_id: subject.subject_id,
              subject_type: subject.subject_type,
              tab: 'permissions',
            },
          }"
          >查看有效权限 →</RouterLink
        >
      </section>
      <DataTable
        preview
        label="审批进度"
        empty="此主体暂无对象授权申请。"
        :source="approvals"
        :columns="approvalColumns"
        :item-key="(row) => row.id"
      >
        <template #toolbar
          ><RouterLink
            class="console-link"
            :to="{
              query: {
                record_id: subject.subject_id,
                subject_type: subject.subject_type,
                tab: 'approvals',
              },
            }"
            >审批记录 →</RouterLink
          ></template
        >
        <template #actions="{ item }"
          ><RouterLink
            class="console-link whitespace-nowrap"
            :to="{ name: 'approvals', query: { ...subjectQuery, approval_id: item.id } }"
            >查看进度</RouterLink
          ></template
        >
      </DataTable>
    </div>
    <DataTable
      v-if="overview || tab === 'requests'"
      :preview="overview"
      :label="overview ? '最近执行' : '近 7 天执行记录'"
      empty="该主体近 7 天没有执行记录。"
      :source="requests"
      :columns="requestColumns"
      :item-key="(row) => row.request_id"
    >
      <template #toolbar
        ><RouterLink class="console-link" :to="{ name: 'sql-requests', query: requestQuery }"
          >全部记录 →</RouterLink
        ></template
      >
      <template #cell="{ column, item }">
        <StatusBadge v-if="column.key === 'status'" :value="item.status" />
        <RouterLink
          v-else-if="column.key === 'app' && item.app_name && item.app_id"
          class="console-link"
          :to="{ name: 'gateway-apps', query: { app_id: item.app_id } }"
          >{{ item.app_name }}</RouterLink
        >
        <RouterLink
          v-else-if="column.key === 'subject' && item.subject_name"
          class="console-link"
          :to="{
            name: 'feishu-subjects',
            query: {
              record_id: subject.subject_id,
              subject_type: subject.subject_type,
              tab: 'permissions',
            },
          }"
          >{{ item.subject_name }}</RouterLink
        >
        <template v-else>{{ column.value?.(item) ?? '—' }}</template>
      </template>
      <template #actions="{ item }"
        ><RouterLink
          class="console-link"
          :to="{ name: 'sql-requests', query: { ...requestQuery, request_id: item.request_id } }"
          >详情 →</RouterLink
        ></template
      >
    </DataTable>
    <template v-if="tab === 'approvals'">
      <DataTable
        label="对象授权申请"
        empty="此主体暂无对象授权申请。"
        :source="approvals"
        :columns="approvalColumns"
        :item-key="(row) => row.id"
      >
        <template #actions="{ item }"
          ><RouterLink
            class="console-link whitespace-nowrap"
            :to="{ name: 'approvals', query: { ...subjectQuery, approval_id: item.id } }"
            >查看进度</RouterLink
          ></template
        >
      </DataTable>
      <DataTable
        label="正则授权申请"
        empty="此主体暂无正则授权申请。"
        :source="regexApprovals"
        :columns="regexColumns"
        :item-key="(row) => row.id"
      >
        <template #actions="{ item }"
          ><RouterLink
            class="console-link whitespace-nowrap"
            :to="{ name: 'approvals', query: { ...subjectQuery, regex_approval_id: item.id } }"
            >查看进度</RouterLink
          ></template
        >
      </DataTable>
    </template>
    <DataTable
      v-if="tab === 'history'"
      label="权限变更"
      empty="此主体暂无可追溯的权限变更。"
      :source="history"
      :columns="historyColumns"
      :item-key="(row) => row.id"
    >
      <template #actions="{ item }"
        ><RouterLink
          class="console-link"
          :to="{ name: 'permission-history', query: { ...subjectQuery, event_id: item.id } }"
          >详情 →</RouterLink
        ></template
      >
    </DataTable>
  </div>
</template>
