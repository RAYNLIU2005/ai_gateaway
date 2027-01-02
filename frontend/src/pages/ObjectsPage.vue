<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { computed, ref, shallowRef, watch } from 'vue'
import { Search } from '@lucide/vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import FieldControl from '@/components/FieldControl.vue'
import ObjectGrants from '@/components/ObjectGrants.vue'
import PageTitle from '@/components/PageTitle.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import { Button } from '@/components/ui/button'
import type { CatalogObject } from '@/lib/contracts'
import { displayTime, kindLabel } from '@/lib/display'
import { catalogObjectKey } from '@/lib/object-catalog'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'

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
const records = usePage('object-catalog', {
  catalogSchema: () => filters.value.schema,
  catalogSearch: () => filters.value.keyword,
  catalogKind: () => filters.value.kind,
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
const isOpen = computed({
  get: () => selection.value !== null,
  set: (open) => {
    if (!open) selection.value = null
  },
})
watch(session.identity, () => (selection.value = null), { flush: 'sync' })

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
    title="数据对象"
    :description="`最近成功同步 ${displayTime(sync?.last_success_at)} · 发现与登记均不自动授权`"
  >
    <template v-if="may('manageCatalogSettings')" #actions
      ><Button as-child variant="outline"
        ><RouterLink :to="{ name: 'catalog-settings' }">目录设置</RouterLink></Button
      ></template
    >
  </PageTitle>
  <form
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
  <div v-if="sync" class="space-y-1 text-sm text-muted-foreground" role="status">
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
    label="表和视图"
    :empty="
      hasFilters ? '没有符合筛选条件的对象，请调整或清除筛选。' : '还没有发现或登记任何对象。'
    "
    :source="records"
    :columns="columns"
    :item-key="catalogObjectKey"
  >
    <template #actions="{ item }"
      ><RouterLink
        class="console-link"
        :to="{ name: 'sql-requests', query: { object_ref: item.schema + '.' + item.object_name } }"
        >访问记录</RouterLink
      >
      <Button
        type="button"
        size="sm"
        variant="ghost"
        :aria-label="`查看 Schema ${item.schema} 中 ${item.object_name} 的授权`"
        @click="selection = item"
        >查看授权</Button
      >
    </template>
  </DataTable>
  <RecordSheet
    v-model:open="isOpen"
    title="对象授权"
    description="默认显示当前有效的网关授权，不代表对象当前一定可查询。"
  >
    <template v-if="selection">
      <dl class="rounded-md border p-3 text-sm">
        <div class="grid grid-cols-[5rem_minmax(0,1fr)] gap-2">
          <dt class="text-muted-foreground">Schema</dt>
          <dd class="font-mono break-all">{{ selection.schema }}</dd>
        </div>
        <div class="grid grid-cols-[5rem_minmax(0,1fr)] gap-2">
          <dt class="text-muted-foreground">对象名称</dt>
          <dd class="font-mono break-all">{{ selection.object_name }}</dd>
        </div>
      </dl>
      <ObjectGrants :key="catalogObjectKey(selection)" :object="selection" />
    </template>
  </RecordSheet>
</template>
