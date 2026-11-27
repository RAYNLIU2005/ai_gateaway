<script setup lang="ts">
import { computed, reactive, ref, shallowRef, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import ActionDialog from './ActionDialog.vue'
import DataTable, { type Column } from './DataTable.vue'
import FieldControl from './FieldControl.vue'
import { adminApi } from '@/lib/api'
import type {
  Application,
  FeishuSubject,
  ObjectRef,
  RegistryObject,
  SubjectType,
} from '@/lib/contracts'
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
  reason: '',
})
const subject = shallowRef<FeishuSubject | null>(null)
const selectingSubject = ref(false)
const objects = ref<ObjectRef[]>([])
const errors = ref<FieldErrors>({})
const subjectRecords = usePage('feishu-subjects', {
  limit: 10,
  enabled: computed(() => open.value && selectingSubject.value),
  subjectType: () => form.subject_type,
})
const registry = usePage('objects', { limit: 10, enabled: open })
const subjectColumns: Column<FeishuSubject>[] = [
  { key: 'name', title: '名称', value: (row) => row.name },
  { key: 'subject_id', title: '飞书主体 ID', mono: true, value: (row) => row.subject_id },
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
    reason: '',
  })
  subject.value = null
  selectingSubject.value = false
  objects.value = []
  errors.value = {}
}
watch(open, (value) => {
  if (value) reset()
})
function changeSubjectType() {
  subject.value = null
  selectingSubject.value = false
  delete errors.value.subject_id
}
function chooseSubject(row: FeishuSubject) {
  if (row.subject_type !== form.subject_type) return
  subject.value = row
  selectingSubject.value = false
  delete errors.value.subject_id
}
const isSelected = (row: ObjectRef) =>
  objects.value.some((candidate) => objectKey(candidate) === objectKey(row))
function chooseObject(row: ObjectRef, selected: boolean) {
  objects.value = objects.value.filter((candidate) => objectKey(candidate) !== objectKey(row))
  if (selected) objects.value.push({ schema: row.schema, object_name: row.object_name })
  delete errors.value.objects
}
async function save(signal: AbortSignal) {
  const payload: Application = {
    subject_type: form.subject_type,
    app_id: form.app_id.trim(),
    tenant_key: form.tenant_key.trim(),
    subject_id: subject.value?.subject_type === form.subject_type ? subject.value.subject_id : '',
    objects: objects.value.map(({ schema, object_name }) => ({ schema, object_name })),
    reason: form.reason.trim(),
  }
  errors.value = validateApplication(payload)
  if (!payload.subject_id) errors.value.subject_id = '请从登记列表选择飞书主体。'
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
          @change="changeSubjectType"
        >
          <option v-for="(label, value) in subjectLabels" :key="value" :value="value">
            {{ label }}
          </option>
        </select></template
      >
    </FieldControl>
    <div class="grid gap-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <p class="text-sm font-medium">
          飞书主体 <span class="text-destructive" aria-hidden="true">*</span>
        </p>
        <Button
          type="button"
          variant="outline"
          size="sm"
          :aria-invalid="!!errors.subject_id"
          :aria-describedby="errors.subject_id ? 'approval-subject-error' : undefined"
          :aria-expanded="selectingSubject"
          @click="selectingSubject = !selectingSubject"
          >{{ selectingSubject ? '收起列表' : subject ? '更换主体' : '选择已登记主体' }}</Button
        >
      </div>
      <p v-if="subject" class="rounded-lg border bg-muted/60 p-3 text-sm break-all">
        {{ subject.name }} · {{ subject.subject_id }}
      </p>
      <p
        v-if="errors.subject_id"
        id="approval-subject-error"
        class="text-xs text-destructive"
        role="alert"
      >
        {{ errors.subject_id }}
      </p>
      <DataTable
        v-if="selectingSubject"
        :source="subjectRecords"
        :columns="subjectColumns"
        :item-key="(row) => row.subject_id"
        label="已登记的飞书主体"
        empty="没有可选主体。请先在飞书主体管理页面登记。"
      >
        <template #actions="{ item }">
          <Button
            type="button"
            variant="outline"
            size="sm"
            :aria-label="`选择主体 ${item.name}`"
            @click="chooseSubject(item)"
            >选择</Button
          >
        </template>
      </DataTable>
    </div>
    <div class="grid gap-4 sm:grid-cols-2">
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
