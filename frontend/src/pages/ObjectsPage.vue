<script setup lang="ts">
import DataTable, { type Column } from '@/components/DataTable.vue'
import PageTitle from '@/components/PageTitle.vue'
import { kindLabel } from '@/lib/display'
import type { RegistryObject } from '@/lib/contracts'
import { usePage } from '@/lib/use-page'
import { objectKey } from '@/lib/validation'

const records = usePage('objects')
const columns: Column<RegistryObject>[] = [
  { key: 'schema', title: 'Schema', mono: true, value: (row) => row.schema },
  { key: 'object_name', title: '对象名称', mono: true, value: (row) => row.object_name },
  { key: 'kind', title: '类型', value: (row) => kindLabel(row.kind) },
]
</script>

<template>
  <PageTitle
    eyebrow="权限与审批"
    title="对象目录"
    description="查看可申请授权的表和视图。此目录为只读，对象由 Schema 与对象名称共同标识。"
  />
  <DataTable
    label="登记对象"
    empty="对象目录为空时，无法为表或视图发起授权申请。"
    :source="records"
    :columns="columns"
    :item-key="objectKey"
  />
</template>
