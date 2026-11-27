<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import ErrorNotice from '@/components/ErrorNotice.vue'
import FieldControl from '@/components/FieldControl.vue'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { adminApi } from '@/lib/api'
import type {
  DirectGrantResult,
  FeishuSubject,
  GrantScope,
  ObjectRef,
  RegistryObject,
} from '@/lib/contracts'
import { grantScopeKey, initialGrantScope, updateGrantSelection } from '@/lib/direct-object-grants'
import { kindLabel, subjectLabels } from '@/lib/display'
import { session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { limits, objectKey, objectLabel } from '@/lib/validation'

const props = defineProps<{ subject: FeishuSubject }>()
const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ saved: [result: DirectGrantResult] }>()
const scopes = shallowRef<GrantScope[]>([])
const scopeKey = ref('')
const loading = ref(false)
const scopeError = shallowRef<unknown>(null)
const reload = ref(0)
const selection = shallowRef(new Map<string, ObjectRef>())
const savedResult = shallowRef<DirectGrantResult>()
const scope = computed(() => scopes.value.find((item) => grantScopeKey(item) === scopeKey.value))
const registry = usePage('objects', {
  limit: 10,
  enabled: computed(() => open.value && !!scope.value),
})
const columns: Column<RegistryObject>[] = [
  { key: 'schema', title: 'Schema', mono: true, value: (row) => row.schema },
  { key: 'object_name', title: '对象名', mono: true, value: (row) => row.object_name },
  { key: 'kind', title: '类型', value: (row) => kindLabel(row.kind) },
]

watch(
  open,
  (visible) => {
    if (visible) {
      selection.value = new Map()
      savedResult.value = undefined
    }
  },
  { immediate: true },
)
watch(
  [open, reload],
  async ([visible], _previous, onCleanup) => {
    scopes.value = []
    scopeKey.value = ''
    scopeError.value = null
    loading.value = visible
    if (!visible) return
    const pending = new AbortController()
    onCleanup(() => pending.abort())
    try {
      const available = await session.read(
        () => adminApi.directGrantScopes(pending.signal),
        pending.signal,
      )
      if (!pending.signal.aborted) {
        scopes.value = available
        scopeKey.value = initialGrantScope(available)
      }
    } catch (error) {
      if (!pending.signal.aborted) scopeError.value = error
    } finally {
      if (!pending.signal.aborted) loading.value = false
    }
  },
  { immediate: true },
)

function choose(item: ObjectRef, checked: boolean) {
  selection.value = updateGrantSelection(selection.value, item, checked)
}
async function save(signal: AbortSignal) {
  const selectedScope = scope.value
  if (!selectedScope || !selection.value.size || selection.value.size > limits.objects) return false
  const { subject_type, subject_id } = props.subject
  const body = { ...selectedScope, objects: [...selection.value.values()] }
  savedResult.value = await session.change(
    (csrf) => adminApi.createDirectGrants(subject_type, subject_id, body, csrf, signal),
    signal,
    'directGrant',
  )
}
function saved() {
  if (savedResult.value) emit('saved', savedResult.value)
}
</script>

<template>
  <ActionDialog
    v-model:open="open"
    title="批量对象授权"
    :description="`${subjectLabels[subject.subject_type]} · ${subject.name}（${subject.subject_id}）。保存后立即生效，无需审批。`"
    submit-label="保存授权"
    :submit="save"
    :submit-disabled="!scope || !selection.size"
    @saved="saved"
  >
    <p v-if="loading" role="status" class="text-sm text-muted-foreground">正在读取可用授权范围…</p>
    <ErrorNotice v-else-if="scopeError" :error="scopeError" />
    <p v-else-if="!scopes.length" role="status" class="text-sm text-muted-foreground">
      没有可用的授权范围。请先为目标应用和租户签发执行令牌。
    </p>
    <FieldControl v-else-if="scopes.length > 1" name="direct-grant-scope" label="授权范围" required>
      <template #default="{ id }">
        <select :id="id" v-model="scopeKey" class="field-select">
          <option disabled value="">请选择应用和租户</option>
          <option v-for="item in scopes" :key="grantScopeKey(item)" :value="grantScopeKey(item)">
            {{ item.app_id }} · {{ item.tenant_key }}
          </option>
        </select>
      </template>
    </FieldControl>
    <p v-else-if="scope" class="rounded-md border px-3 py-2 text-sm break-all">
      授权范围：{{ scope.app_id }} · {{ scope.tenant_key }}（已自动选择）
    </p>
    <div v-if="!loading">
      <Button size="sm" variant="outline" type="button" @click="reload++">刷新授权范围</Button>
    </div>
    <div v-if="scope" class="grid gap-2">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <p class="text-sm font-medium">授权对象</p>
        <p class="text-xs text-muted-foreground" aria-live="polite">
          已选择 {{ selection.size }} / {{ limits.objects }} 项
        </p>
      </div>
      <div v-if="selection.size" class="flex flex-wrap gap-1.5" aria-label="已选对象">
        <Button
          v-for="[key, item] in selection"
          :key="key"
          type="button"
          variant="secondary"
          size="sm"
          class="h-auto max-w-full whitespace-normal break-all"
          :aria-label="`移除对象 ${objectLabel(item)}`"
          @click="choose(item, false)"
          >{{ objectLabel(item) }} ×</Button
        >
      </div>
      <DataTable
        :source="registry"
        :columns="columns"
        :item-key="objectKey"
        label="已登记对象"
        empty="没有可授予的对象。"
      >
        <template #actions="{ item }">
          <Checkbox
            :model-value="selection.has(objectKey(item))"
            :disabled="selection.size >= limits.objects && !selection.has(objectKey(item))"
            :aria-label="`选择对象 ${objectLabel(item)}`"
            @update:model-value="(value) => choose(item, value === true)"
          />
        </template>
      </DataTable>
    </div>
  </ActionDialog>
</template>
