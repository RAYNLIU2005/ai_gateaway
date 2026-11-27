<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import { Button } from '@/components/ui/button'
import { adminApi } from '@/lib/api'
import type { FeishuSubject, GrantedSubjectObject } from '@/lib/contracts'
import { kindLabel, subjectLabels } from '@/lib/display'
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
const revoking = shallowRef<GrantedSubjectObject | null>(null)
const revokeOpen = ref(false)
const notice = ref('')
watch([open, () => props.subject], () => {
  revokeOpen.value = false
  revoking.value = null
  notice.value = ''
})
watch(canRevoke, (allowed) => {
  if (!allowed) {
    revokeOpen.value = false
    revoking.value = null
  }
})
const columns: Column<GrantedSubjectObject>[] = [
  { key: 'schema', title: 'Schema', mono: true, value: (row) => row.schema },
  { key: 'object_name', title: '对象名', mono: true, value: (row) => row.object_name },
  { key: 'kind', title: '类型', value: (row) => kindLabel(row.kind) },
  { key: 'app_id', title: '应用', mono: true, value: (row) => row.app_id },
  { key: 'tenant_key', title: '租户', mono: true, value: (row) => row.tenant_key },
  { key: 'source', title: '来源', value: (row) => (row.approval_id ? '审批授权' : '直接授权') },
]

function startRevoke(row: GrantedSubjectObject) {
  notice.value = ''
  revoking.value = row
  revokeOpen.value = true
}

async function revoke(signal: AbortSignal) {
  const row = revoking.value
  if (!row) return false
  await session.change((csrf) => adminApi.revokeGrant(row.id, csrf, signal), signal, 'revokeGrant')
}

function revoked() {
  revoking.value = null
  notice.value = '对象授权已移除。'
  void grants.reload()
}
</script>

<template>
  <RecordSheet
    v-model:open="open"
    wide
    title="已授权对象"
    :description="`${subjectLabels[subject.subject_type]} · ${subject.name}。按应用和租户列出未撤销且仍在登记清单中的授权。`"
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
      <template v-if="canRevoke" #actions="{ item }">
        <Button
          type="button"
          size="sm"
          variant="ghost"
          class="text-destructive"
          @click="startRevoke(item)"
          >移除授权</Button
        >
      </template>
    </DataTable>
    <ActionDialog
      v-if="open && canRevoke"
      v-model:open="revokeOpen"
      title="移除对象授权"
      :description="
        revoking
          ? `移除 ${subject.name} 对 ${objectLabel(revoking)} 的授权（应用：${revoking.app_id}，租户：${revoking.tenant_key}）。其他范围的授权不受影响，历史记录保留。`
          : '移除后，此项授权不再生效。'
      "
      submit-label="确认移除"
      destructive
      :submit="revoke"
      @saved="revoked"
    />
  </RecordSheet>
</template>
