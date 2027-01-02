<script setup lang="ts">
import { ref } from 'vue'
import { RouterLink } from 'vue-router'
import DataTable, { type Column } from '@/components/DataTable.vue'
import type { CatalogGrant, ObjectRef, SubjectType } from '@/lib/contracts'
import {
  displayTime,
  grantSourceLabel,
  registeredSubjectDisplayName,
  subjectLabels,
} from '@/lib/display'
import { usePage } from '@/lib/use-page'

const props = defineProps<{ object: ObjectRef }>()
const subjectType = ref<SubjectType | ''>('')
const includeInactive = ref(false)
const records = usePage('object-catalog/grants', {
  objectGrants: () => ({
    schema: props.object.schema,
    object_name: props.object.object_name,
    subject_type: subjectType.value || undefined,
    include_inactive: includeInactive.value,
  }),
})
const statusLabels: Record<CatalogGrant['status'], string> = {
  effective: '有效',
  revoked: '已撤销',
  object_unregistered: '对象未登记',
}
const columns: Column<CatalogGrant>[] = [
  { key: 'subject', title: '授权主体' },
  { key: 'source', title: '来源', value: grantSourceLabel },
  { key: 'status', title: '状态', value: (row) => statusLabels[row.status] },
  { key: 'updated_at', title: '更新时间', value: (row) => displayTime(row.updated_at) },
]
</script>

<template>
  <div class="flex flex-wrap items-center gap-x-4 gap-y-3 text-sm">
    <label class="flex items-center gap-2">
      主体类型
      <select v-model="subjectType" class="rounded-md border bg-background px-2 py-1.5">
        <option value="">全部</option>
        <option value="person">个人</option>
        <option value="group">群</option>
      </select>
    </label>
    <label class="flex items-center gap-2">
      <input v-model="includeInactive" type="checkbox" class="size-4" />显示未生效和已撤销授权
    </label>
  </div>
  <DataTable
    label="授权记录"
    :empty="includeInactive ? '没有符合条件的授权记录。' : '当前筛选条件下没有有效授权。'"
    :source="records"
    :columns="columns"
    :item-key="(row) => row.id"
  >
    <template #cell="{ column, item }">
      <template v-if="column.key === 'subject'">
        <div class="whitespace-normal break-all">
          {{ subjectLabels[item.subject_type] }} ·
          <RouterLink
            class="console-link"
            :to="{
              name: 'feishu-subjects',
              query: {
                record_id: item.subject_id,
                subject_type: item.subject_type,
                tab: 'permissions',
              },
            }"
            >{{ registeredSubjectDisplayName(item) }}</RouterLink
          >
        </div>
        <div class="font-mono text-xs whitespace-normal break-all text-muted-foreground">
          {{ item.subject_id }}
        </div>
      </template>
      <template v-else>{{ column.value?.(item) ?? '—' }}</template>
    </template>
  </DataTable>
</template>
