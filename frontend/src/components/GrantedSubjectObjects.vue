<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { adminApi } from '@/lib/api'
import type { FeishuSubject, GrantedSubjectObject } from '@/lib/contracts'
import { displayTime, grantSourceLabel, kindLabel, subjectLabels } from '@/lib/display'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { objectLabel } from '@/lib/validation'

const props = defineProps<{ subject: FeishuSubject }>()
const open = defineModel<boolean>('open', { required: true })
const grants = usePage('subject-object-grants', {
  grantSubject: () => props.subject,
  enabled: open,
})
const canRevoke = computed(() => may('revokeGrant'))
type Revocation = { row: GrantedSubjectObject } | { ids: GrantedSubjectObject['id'][] }
const revoking = shallowRef<Revocation | null>(null)
const selection = ref(new Set<GrantedSubjectObject['id']>())
const pageItems = computed(() => grants.page.value?.items ?? [])
const pageChecked = computed(() => {
  if (!selection.value.size) return false
  return selection.value.size === pageItems.value.length ? true : 'indeterminate'
})
const revokeOpen = ref(false)
const notice = ref('')
watch([open, () => props.subject], () => {
  revokeOpen.value = false
  revoking.value = null
  notice.value = ''
  selection.value.clear()
})
watch(grants.page, () => selection.value.clear())
watch(canRevoke, (allowed) => {
  if (!allowed) {
    revokeOpen.value = false
    revoking.value = null
    selection.value.clear()
  }
})
const columns: Column<GrantedSubjectObject>[] = [
  { key: 'schema', title: 'Schema', mono: true, value: (row) => row.schema },
  { key: 'object_name', title: '对象名', mono: true, value: (row) => row.object_name },
  { key: 'kind', title: '类型', value: (row) => kindLabel(row.kind) },
  { key: 'app_id', title: '应用', mono: true, value: (row) => row.app_id },
  { key: 'tenant_key', title: '租户', mono: true, value: (row) => row.tenant_key },
  { key: 'source', title: '来源', value: grantSourceLabel },
  { key: 'updated_at', title: '更新时间', value: (row) => displayTime(row.updated_at) },
]

function choose(row: GrantedSubjectObject, checked: boolean) {
  if (checked) selection.value.add(row.id)
  else selection.value.delete(row.id)
}

function choosePage(checked: boolean) {
  selection.value = new Set(checked ? pageItems.value.map((row) => row.id) : [])
}

function startRevoke(target: Revocation) {
  notice.value = ''
  revoking.value = target
  revokeOpen.value = true
}

async function revoke(signal: AbortSignal) {
  const target = revoking.value
  if (!target) return false
  const { subject_type, subject_id } = props.subject
  await session.change(
    (csrf) =>
      'row' in target
        ? adminApi.revokeGrant(target.row.id, csrf, signal)
        : adminApi.revokeSubjectGrants(subject_type, subject_id, target.ids, csrf, signal),
    signal,
    'revokeGrant',
  )
}

function revoked() {
  const target = revoking.value
  revoking.value = null
  selection.value.clear()
  notice.value =
    target && 'ids' in target ? `所选 ${target.ids.length} 条授权已移除。` : '对象授权已移除。'
  void grants.reload()
}

const revokeDescription = computed(() => {
  const target = revoking.value
  if (!target) return ''
  if ('ids' in target) {
    return `移除 ${subjectLabels[props.subject.subject_type]}「${props.subject.name}」所选的 ${target.ids.length} 条授权。所选对象的全部授权来源将撤销，扫描不会自动加回。其他授权和历史记录保留。`
  }
  const row = target.row
  return `移除 ${props.subject.name} 对 ${objectLabel(row)} 的授权（应用：${row.app_id}，租户：${row.tenant_key}）。撤销该范围内的全部来源，扫描不会自动加回。其他范围和历史记录保留。`
})
</script>

<template>
  <RecordSheet
    v-model:open="open"
    wide
    title="已授权对象"
    :description="`${subjectLabels[subject.subject_type]} · ${subject.name}。按应用列出当前租户未撤销且仍在登记清单中的授权。`"
  >
    <p
      v-if="notice"
      role="status"
      class="rounded-lg border bg-accent px-4 py-3 text-sm text-accent-foreground"
    >
      {{ notice }}
    </p>
    <DataTable
      label="有效授权"
      empty="此主体没有已授权的对象。"
      :source="grants"
      :columns="columns"
      :item-key="(row) => row.id"
      center-actions
    >
      <template v-if="canRevoke" #toolbar>
        <Button
          type="button"
          size="sm"
          variant="destructive"
          :disabled="!selection.size || !grants.page.value"
          @click="startRevoke({ ids: [...selection] })"
          >批量移除（{{ selection.size }}）</Button
        >
      </template>
      <template v-if="canRevoke" #actionsHeader>
        <div class="flex items-center justify-center gap-2">
          <Checkbox
            :model-value="pageChecked"
            :aria-label="pageChecked === true ? '取消全选本页授权' : '全选本页授权'"
            @update:model-value="(value) => choosePage(value === true)"
          />
          <span>操作</span>
        </div>
      </template>
      <template v-if="canRevoke" #actions="{ item }">
        <Checkbox
          class="self-center"
          :model-value="selection.has(item.id)"
          :aria-label="`选择 ${objectLabel(item)} 的授权（应用：${item.app_id}，租户：${item.tenant_key}）`"
          @update:model-value="(value) => choose(item, value === true)"
        />
        <Button
          type="button"
          size="sm"
          variant="ghost"
          class="text-destructive"
          @click="startRevoke({ row: item })"
          >移除授权</Button
        >
      </template>
    </DataTable>
    <ActionDialog
      v-if="open && canRevoke"
      v-model:open="revokeOpen"
      :title="revoking && 'ids' in revoking ? '批量移除对象授权' : '移除对象授权'"
      :description="revokeDescription"
      submit-label="确认移除"
      destructive
      :submit="revoke"
      @saved="revoked"
    />
  </RecordSheet>
</template>
