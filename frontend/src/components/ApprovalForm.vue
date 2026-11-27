<script setup lang="ts">
import { computed, reactive, ref, shallowRef, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import ActionDialog from './ActionDialog.vue'
import DataTable, { type Column } from './DataTable.vue'
import FieldControl from './FieldControl.vue'
import { adminApi } from '@/lib/api'
import type { Application, Group, ObjectRef, RegistryObject, SubjectType } from '@/lib/contracts'
import { kindLabel, subjectLabels } from '@/lib/display'
import { session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import {
  limits,
  objectKey,
  objectLabel,
  validateApplication,
  type FieldErrors,
} from '@/lib/validation'

const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ saved: [] }>()
const form = reactive({
  subject_type: 'group' as SubjectType,
  app_id: '',
  tenant_key: '',
  subject_id: '',
  reason: '',
})
const group = shallowRef<Group | null>(null)
const selectingGroup = ref(false)
const objects = ref<ObjectRef[]>([])
const errors = ref<FieldErrors>({})
const groupRecords = usePage('groups', {
  limit: 10,
  enabled: computed(() => open.value && form.subject_type === 'group' && selectingGroup.value),
})
const registry = usePage('objects', { limit: 10, enabled: open })
const groupColumns: Column<Group>[] = [
  { key: 'name', title: '群名称', value: (row) => row.name },
  { key: 'chat', title: '飞书群 ID', mono: true, value: (row) => row.chat_id },
  { key: 'app', title: '应用 ID', mono: true, value: (row) => row.app_id },
  { key: 'tenant', title: '租户标识', mono: true, value: (row) => row.tenant_key },
  { key: 'enabled', title: '状态', value: (row) => (row.enabled ? '已启用' : '已停用') },
]
const objectColumns: Column<RegistryObject>[] = [
  { key: 'schema', title: 'Schema', mono: true, value: (row) => row.schema },
  { key: 'object_name', title: '对象名', mono: true, value: (row) => row.object_name },
  { key: 'kind', title: '类型', value: (row) => kindLabel(row.kind) },
]
function reset() {
  Object.assign(form, {
    subject_type: 'group',
    app_id: '',
    tenant_key: '',
    subject_id: '',
    reason: '',
  })
  group.value = null
  selectingGroup.value = false
  objects.value = []
  errors.value = {}
}
watch(open, (value) => {
  if (value) reset()
})
function resetSubjectErrors() {
  delete errors.value.subject_id
  delete errors.value.app_id
  delete errors.value.tenant_key
  selectingGroup.value = false
}
function chooseGroup(row: Group) {
  group.value = row
  resetSubjectErrors()
}
const isSelected = (row: ObjectRef) =>
  objects.value.some((candidate) => objectKey(candidate) === objectKey(row))
function chooseObject(row: ObjectRef, selected: boolean) {
  objects.value = objects.value.filter((candidate) => objectKey(candidate) !== objectKey(row))
  if (selected) objects.value.push({ schema: row.schema, object_name: row.object_name })
  delete errors.value.objects
}
async function save(signal: AbortSignal) {
  const fromGroup = form.subject_type === 'group'
  const payload: Application = {
    subject_type: form.subject_type,
    app_id: fromGroup ? (group.value?.app_id ?? '') : form.app_id.trim(),
    tenant_key: fromGroup ? (group.value?.tenant_key ?? '') : form.tenant_key.trim(),
    subject_id: fromGroup ? (group.value?.chat_id ?? '') : form.subject_id.trim(),
    objects: objects.value.map(({ schema, object_name }) => ({ schema, object_name })),
    reason: form.reason.trim(),
  }
  errors.value = validateApplication(payload)
  if (fromGroup && !group.value) errors.value.subject_id = '请从登记列表选择飞书群。'
  if (Object.keys(errors.value).length) return false
  await session.change((csrf) => adminApi.apply(payload, csrf, signal), signal, 'applyGrant')
}
</script>

<template>
  <ActionDialog
    v-model:open="open"
    title="发起对象授权申请"
    description="每个申请仅针对一个群或一个私聊用户。申请不会立即授权，也不需要提供 SQL。"
    submit-label="提交申请"
    :submit="save"
    @saved="emit('saved')"
  >
    <FieldControl
      name="approval-subject-type"
      label="主体类型"
      :error="errors.subject_type"
      required
    >
      <template #default="{ id }"
        ><select
          :id="id"
          v-model="form.subject_type"
          class="field-select"
          @change="resetSubjectErrors"
        >
          <option v-for="(label, value) in subjectLabels" :key="value" :value="value">
            {{ label }}
          </option>
        </select></template
      >
    </FieldControl>
    <div v-if="form.subject_type === 'group'" class="grid gap-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <p class="text-sm font-medium">
          飞书群 <span class="text-destructive" aria-hidden="true">*</span>
        </p>
        <Button
          type="button"
          size="sm"
          variant="outline"
          :aria-invalid="!!errors.subject_id"
          :aria-describedby="errors.subject_id ? 'approval-group-error' : undefined"
          :aria-expanded="selectingGroup"
          @click="selectingGroup = !selectingGroup"
          >{{ selectingGroup ? '收起群列表' : group ? '更换所选群' : '从已登记群选择' }}</Button
        >
      </div>
      <span v-if="group" class="rounded-lg border bg-muted/60 p-3 text-sm break-all"
        >{{ group.name }} · {{ group.chat_id }}<br /><span class="text-xs text-muted-foreground"
          >{{ group.app_id }} · {{ group.tenant_key }}{{ group.enabled ? '' : ' · 已停用' }}</span
        ></span
      >
      <p v-else class="text-xs text-muted-foreground">
        可以为停用群预设权限。群仍需单独启用才能使用权限。
      </p>
      <p
        v-if="errors.subject_id"
        id="approval-group-error"
        class="text-xs text-destructive"
        role="alert"
      >
        {{ errors.subject_id }}
      </p>
      <DataTable
        v-if="selectingGroup"
        :source="groupRecords"
        :columns="groupColumns"
        :item-key="(row) => row.id"
        label="已登记的群"
        empty="还没有可选择的群。请先在飞书群管理页面登记。"
      >
        <template #actions="{ item }"
          ><Button
            type="button"
            variant="outline"
            size="sm"
            :aria-label="`选择飞书群 ${item.name}`"
            @click="chooseGroup(item)"
            >选择</Button
          ></template
        >
      </DataTable>
    </div>
    <div v-else class="grid gap-4 sm:grid-cols-2">
      <FieldControl
        v-model="form.app_id"
        name="approval-app"
        label="应用 ID"
        :error="errors.app_id"
        required
      />
      <FieldControl
        v-model="form.tenant_key"
        name="approval-tenant"
        label="租户标识"
        :error="errors.tenant_key"
        required
      />
      <FieldControl
        v-model="form.subject_id"
        name="approval-person"
        label="用户 Open ID"
        :error="errors.subject_id"
        required
      />
    </div>
    <div
      class="grid gap-2"
      role="group"
      aria-labelledby="approval-objects-label"
      :aria-describedby="errors.objects ? 'approval-objects-error' : undefined"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span id="approval-objects-label" class="text-sm font-medium"
          >授权对象 <span class="text-destructive" aria-hidden="true">*</span></span
        ><span class="text-xs text-muted-foreground" aria-live="polite"
          >已选择 {{ objects.length }} / {{ limits.objects }} 项</span
        >
      </div>
      <div v-if="objects.length" class="flex flex-wrap gap-1.5" aria-label="已选对象">
        <Button
          v-for="item in objects"
          :key="objectKey(item)"
          type="button"
          variant="secondary"
          size="sm"
          class="h-auto max-w-full whitespace-normal break-all"
          :aria-label="`移除对象 ${objectLabel(item)}`"
          @click="chooseObject(item, false)"
          >{{ objectLabel(item) }} ×</Button
        >
      </div>
      <p
        v-if="errors.objects"
        id="approval-objects-error"
        role="alert"
        class="text-xs text-destructive"
      >
        {{ errors.objects }}
      </p>
      <DataTable
        :source="registry"
        :columns="objectColumns"
        :item-key="objectKey"
        label="对象目录"
        empty="目录目前没有可申请的对象。"
      >
        <template #actions="{ item }"
          ><Checkbox
            :model-value="isSelected(item)"
            :aria-label="`选择对象 ${objectLabel(item)}`"
            :aria-invalid="!!errors.objects"
            :aria-describedby="errors.objects ? 'approval-objects-error' : undefined"
            @update:model-value="(value) => chooseObject(item, value === true)"
        /></template>
      </DataTable>
    </div>
    <FieldControl
      v-model="form.reason"
      name="approval-reason"
      label="申请理由"
      :error="errors.reason"
      :hint="`最多 ${limits.reason} 字。`"
      multiline
      required
    />
  </ActionDialog>
</template>
