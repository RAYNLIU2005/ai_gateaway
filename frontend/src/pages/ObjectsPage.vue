<script setup lang="ts">
import { computed, shallowRef, watch } from 'vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import ObjectGrants from '@/components/ObjectGrants.vue'
import PageTitle from '@/components/PageTitle.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import { Button } from '@/components/ui/button'
import type { CatalogObject } from '@/lib/contracts'
import { displayTime, kindLabel } from '@/lib/display'
import { catalogObjectKey } from '@/lib/object-catalog'
import { session } from '@/lib/session'
import { usePage } from '@/lib/use-page'

const records = usePage('object-catalog')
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
    eyebrow="权限与审批"
    title="对象目录"
    description="后台定时同步业务库的表和视图。发现对象不会自动登记或授权，只有已登记对象可用于申请授权。"
  />
  <div v-if="sync" class="space-y-1 text-sm text-muted-foreground" role="status">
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
    empty="还没有发现或登记任何对象。"
    :source="records"
    :columns="columns"
    :item-key="catalogObjectKey"
  >
    <template #actions="{ item }">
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
