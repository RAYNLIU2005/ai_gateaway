<script setup lang="ts">
import { RouterLink, useRoute } from 'vue-router'
import { computed, ref, shallowRef, watch } from 'vue'
import { Search } from '@lucide/vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import FieldControl from '@/components/FieldControl.vue'
import ObjectGrants from '@/features/authorization/components/ObjectGrants.vue'
import PageTitle from '@/components/PageTitle.vue'
import DetailState from '@/components/DetailState.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { adminApi } from '@/lib/api'
import { beijingDateRange } from '@/features/analytics/dashboard'
import { Button } from '@/components/ui/button'
import type {
  AuditEventSummary,
  CatalogObject,
  ObjectRef,
  SqlRequestSummary,
} from '@/lib/contracts'
import { actorDisplayName, displayTime, kindLabel, show } from '@/lib/display'
import { catalogObjectKey } from '@/features/catalog/object-catalog'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'

const route = useRoute()
const schema = ref('')
const keyword = ref('')
const kinds = [
  'table',
  'partitioned_table',
  'view',
  'materialized_view',
  'foreign_table',
] satisfies CatalogObject['kind'][]
const kind = ref<CatalogObject['kind'] | ''>('')
const filters = shallowRef<{ schema: string; keyword: string; kind?: CatalogObject['kind'] }>({
  schema: '',
  keyword: '',
})
const hasFilters = computed(
  () => !!(filters.value.schema || filters.value.keyword || filters.value.kind),
)
const detailSchema = computed(() =>
  typeof route.query.schema === 'string' ? route.query.schema : '',
)
const detailObjectName = computed(() =>
  typeof route.query.object_name === 'string' ? route.query.object_name : '',
)
const objectRef = computed<ObjectRef | null>(() =>
  detailSchema.value && detailObjectName.value
    ? { schema: detailSchema.value, object_name: detailObjectName.value }
    : null,
)
const records = usePage('object-catalog', {
  catalogSchema: () => filters.value.schema,
  catalogSearch: () => filters.value.keyword,
  catalogKind: () => filters.value.kind,
  enabled: () => !objectRef.value,
})

function search() {
  filters.value = {
    schema: schema.value.trim(),
    keyword: keyword.value.trim(),
    kind: kind.value || undefined,
  }
}
function clear() {
  schema.value = keyword.value = kind.value = ''
  search()
}
const sync = computed(() => records.page.value?.sync)
const selection = shallowRef<CatalogObject | null>(null)
const detailLoading = ref(false)
const detailError = shallowRef<unknown>(null)
const reload = ref(0)
watch(
  [objectRef, reload],
  async ([ref], _, cleanup) => {
    selection.value = null
    detailError.value = null
    detailLoading.value = Boolean(ref)
    if (!ref) return
    const controller = new AbortController()
    const { signal } = controller
    cleanup(() => controller.abort())
    try {
      const page = await session.read(() => adminApi.catalogObject(ref, signal), signal)
      if (!signal.aborted) selection.value = page.items[0] ?? null
    } catch (error) {
      if (!signal.aborted) detailError.value = error
    } finally {
      if (!signal.aborted) detailLoading.value = false
    }
  },
  { immediate: true },
)
const tabs = { grants: '授权主体', requests: '访问记录', history: '变更历史' } as const
const tab = computed(() =>
  route.query.tab === 'history'
    ? 'history'
    : route.query.tab === 'requests'
      ? 'requests'
      : 'grants',
)
const sqlFilter = computed(() => ({
  ...beijingDateRange(7),
  object_ref: objectRef.value
    ? `${objectRef.value.schema}.${objectRef.value.object_name}`
    : undefined,
}))
const requests = usePage('sql-requests', {
  enabled: () => !!selection.value && tab.value === 'requests',
  sqlRequestFilter: sqlFilter,
})
const history = usePage('permission-changes', {
  enabled: () => !!selection.value && tab.value === 'history',
  historyObject: () => objectRef.value ?? undefined,
})
const requestColumns: Column<SqlRequestSummary>[] = [
  { key: 'time', title: '时间', value: (row) => displayTime(row.created_at) },
  { key: 'app', title: '执行应用', value: (row) => row.app_name || row.agent_name },
  { key: 'subject', title: '授权主体', value: (row) => row.subject_name },
  { key: 'status', title: '状态' },
  {
    key: 'duration',
    title: '耗时',
    value: (row) => (row.elapsed_ms == null ? null : `${row.elapsed_ms} ms`),
  },
]
const historyColumns: Column<AuditEventSummary>[] = [
  { key: 'time', title: '时间', value: (row) => displayTime(row.created_at) },
  { key: 'actor', title: '操作者', value: actorDisplayName },
  { key: 'action', title: '动作', value: (row) => row.action },
  { key: 'resource', title: '资源', value: (row) => show(row.resource) },
]
const columns: Column<CatalogObject>[] = [
  { key: 'schema', title: 'Schema', mono: true, value: (row) => row.schema },
  { key: 'object_name', title: '对象名称', mono: true, value: (row) => row.object_name },
  { key: 'kind', title: '类型', value: (row) => kindLabel(row.kind) },
  { key: 'usage_count', title: '累计使用次数', value: (row) => row.usage_count },
  { key: 'registered', title: '登记状态', value: (row) => (row.registered ? '已登记' : '未登记') },
  {
    key: 'discovered',
    title: '发现状态',
    value: (row) => (row.discovered ? '已发现' : sync.value?.last_success_at ? '未发现' : '待同步'),
  },
]
</script>

<template>
  <PageTitle
    eyebrow="访问管理"
    :title="objectRef ? `${objectRef.schema}.${objectRef.object_name}` : '数据对象'"
    :description="
      selection
        ? `${selection.discovered ? '已发现' : '未发现'} · ${selection.registered ? '已登记' : '未登记'}`
        : objectRef
          ? ''
          : `最近成功同步 ${displayTime(sync?.last_success_at)} · 发现与登记均不自动授权`
    "
  >
    <template v-if="objectRef" #back
      ><RouterLink class="console-back" :to="{ name: 'objects' }"
        >‹ 返回数据对象</RouterLink
      ></template
    >
    <template v-if="!objectRef && may('manageCatalogSettings')" #actions
      ><Button as-child variant="outline"
        ><RouterLink :to="{ name: 'catalog-settings' }">目录设置</RouterLink></Button
      ></template
    >
  </PageTitle>
  <form
    v-if="!objectRef"
    class="data-panel grid gap-3 p-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)] lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_minmax(0,1fr)_auto] lg:items-end"
    role="search"
    aria-label="对象目录检索"
    @submit.prevent="search"
  >
    <FieldControl
      v-model="schema"
      name="catalog-schema"
      label="Schema"
      type="search"
      placeholder="完整 Schema，例如 dwd"
      autocomplete="off"
      :maxlength="63"
    />
    <FieldControl
      v-model="keyword"
      name="catalog-keyword"
      label="关键词"
      type="search"
      placeholder="对象名或 Schema.对象名"
      autocomplete="off"
      :maxlength="127"
    />
    <label class="flex flex-col gap-2 text-sm font-medium">
      类型
      <select v-model="kind" name="catalog-kind" class="h-9 rounded-md border bg-background px-3">
        <option value="">全部类型</option>
        <option v-for="item in kinds" :key="item" :value="item">{{ kindLabel(item) }}</option>
      </select>
    </label>
    <div class="flex flex-wrap items-center gap-2">
      <Button type="submit" variant="outline"><Search aria-hidden="true" />搜索</Button>
      <Button
        type="button"
        variant="ghost"
        :disabled="!schema && !keyword && !kind && !hasFilters"
        @click="clear"
        >清除筛选</Button
      >
    </div>
  </form>
  <div v-if="sync && !objectRef" class="space-y-1 text-sm text-muted-foreground" role="status">
    <p>同步状态更新时间：{{ displayTime(sync.updated_at) }}</p>
    <p>
      最近成功同步：{{ sync.last_success_at ? displayTime(sync.last_success_at) : '尚未成功同步' }}
    </p>
    <p v-if="sync.status === 'pending'">等待首次后台同步。</p>
    <p v-else-if="sync.status === 'failed'" class="font-medium text-destructive">
      最近一次同步失败（{{ displayTime(sync.last_attempt_at) }}）。{{
        sync.last_success_at ? '正在显示上次成功同步的结果。' : '目前仅显示已登记对象。'
      }}
    </p>
  </div>
  <DataTable
    v-if="!objectRef"
    label="表和视图"
    :empty="
      hasFilters ? '没有符合筛选条件的对象，请调整或清除筛选。' : '还没有发现或登记任何对象。'
    "
    :source="records"
    :columns="columns"
    :item-key="catalogObjectKey"
  >
    <template #cell="{ column, item }">
      <RouterLink
        v-if="column.key === 'object_name'"
        class="console-link"
        :to="{ name: 'objects', query: { schema: item.schema, object_name: item.object_name } }"
        >{{ item.object_name }}</RouterLink
      >
      <template v-else>{{ column.value?.(item) ?? '—' }}</template>
    </template>
    <template #actions="{ item }">
      <RouterLink
        class="console-link whitespace-nowrap"
        :to="{ name: 'objects', query: { schema: item.schema, object_name: item.object_name } }"
        >查看授权 →</RouterLink
      >
    </template>
  </DataTable>
  <template v-if="objectRef">
    <DetailState :loading="detailLoading" :error="detailError" @retry="reload++" />
    <p v-if="!selection && !detailLoading && !detailError" class="console-empty">
      当前目录没有此数据对象。
    </p>
    <template v-if="selection">
      <nav class="console-tabs console-detail-tabs" aria-label="对象详情">
        <RouterLink
          v-for="(label, key) in tabs"
          :key="key"
          :aria-current="tab === key ? 'page' : undefined"
          :to="{
            name: 'objects',
            query: { ...objectRef, tab: key === 'grants' ? undefined : key },
          }"
          >{{ label }}</RouterLink
        >
      </nav>
      <div v-if="tab === 'grants'" class="console-panel space-y-4">
        <h2 class="font-semibold">当前有效授权</h2>
        <ObjectGrants :key="catalogObjectKey(selection)" :object="selection" />
      </div>
      <DataTable
        v-else-if="tab === 'requests'"
        label="近 7 天访问记录"
        empty="近 7 天没有本对象的可归属请求。"
        :source="requests"
        :columns="requestColumns"
        :item-key="(row) => row.request_id"
      >
        <template #toolbar
          ><RouterLink class="console-link" :to="{ name: 'sql-requests', query: sqlFilter }"
            >全部请求 →</RouterLink
          ></template
        >
        <template #cell="{ column, item }"
          ><StatusBadge v-if="column.key === 'status'" :value="item.status" /><template v-else>{{
            column.value?.(item) ?? '—'
          }}</template></template
        >
        <template #actions="{ item }"
          ><RouterLink
            class="console-link whitespace-nowrap"
            :to="{ name: 'sql-requests', query: { ...sqlFilter, request_id: item.request_id } }"
            >详情 →</RouterLink
          ></template
        >
      </DataTable>
      <DataTable
        v-else
        label="权限变更"
        empty="暂无可归属至本对象的权限变更。"
        :source="history"
        :columns="historyColumns"
        :item-key="(row) => row.id"
      >
        <template #actions="{ item }"
          ><RouterLink
            class="console-link whitespace-nowrap"
            :to="{ name: 'permission-history', query: { ...objectRef, event_id: item.id } }"
            >详情 →</RouterLink
          ></template
        >
      </DataTable>
    </template>
  </template>
</template>
