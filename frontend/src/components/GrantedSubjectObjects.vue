<script setup lang="ts">
import DataTable, { type Column } from '@/components/DataTable.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import type { FeishuSubject, GrantedSubjectObject } from '@/lib/contracts'
import { kindLabel, subjectLabels } from '@/lib/display'
import { usePage } from '@/lib/use-page'

const props = defineProps<{ subject: FeishuSubject }>()
const open = defineModel<boolean>('open', { required: true })
const grants = usePage('subject-object-grants', {
  grantSubject: () => props.subject,
  enabled: open,
})
const columns: Column<GrantedSubjectObject>[] = [
  { key: 'schema', title: 'Schema', mono: true, value: (row) => row.schema },
  { key: 'object_name', title: '对象名', mono: true, value: (row) => row.object_name },
  { key: 'kind', title: '类型', value: (row) => kindLabel(row.kind) },
  { key: 'app_id', title: '应用', mono: true, value: (row) => row.app_id },
  { key: 'tenant_key', title: '租户', mono: true, value: (row) => row.tenant_key },
  { key: 'source', title: '来源', value: (row) => (row.approval_id ? '审批授权' : '直接授权') },
]
</script>

<template>
  <RecordSheet
    v-model:open="open"
    wide
    title="已授权对象"
    :description="`${subjectLabels[subject.subject_type]} · ${subject.name}。按应用和租户列出未撤销且仍在登记清单中的授权。`"
  >
    <DataTable
      label="有效授权"
      empty="此主体没有已授权的对象。"
      :source="grants"
      :columns="columns"
      :item-key="(row) => row.id"
    />
  </RecordSheet>
</template>
