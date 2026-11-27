<script setup lang="ts">
import { computed, reactive, ref, shallowRef, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import ActionDialog from './ActionDialog.vue'
import DataTable, { type Column } from './DataTable.vue'
import FieldControl from './FieldControl.vue'
import { adminApi } from '@/lib/api'
import type { Application, FeishuSubject, ObjectRef, RegistryObject } from '@/lib/contracts'
import { kindLabel } from '@/lib/display'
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
  subjectType: 'person',
})
const registry = usePage('objects', { limit: 10, enabled: open })
const subjectColumns: Column<FeishuSubject>[] = [
  { key: 'name', title: '名称', value: (row) => row.name },
  { key: 'subject_id', title: '飞书 open_id', mono: true, value: (row) => row.subject_id },
]
const objectColumns: Column<RegistryObject>[] = [
  { key: 'schema', title: 'Schema', mono: true, value: (row) => row.schema },
  { key: 'object_name', title: '对象名', mono: true, value: (row) => row.object_name },
  { key: 'kind', title: '类型', value: (row) => kindLabel(row.kind) },
]
function reset() {
  Object.assign(form, {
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
function chooseSubject(row: FeishuSubject) {
  if (row.subject_type !== 'person') return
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
    subject_type: 'person',
    app_id: form.app_id.trim(),
    tenant_key: form.tenant_key.trim(),
    subject_id: subject.value?.subject_id ?? '',
    objects: objects.value.map(({ schema, object_name }) => ({ schema, object_name })),
    reason: form.reason.trim(),
  }
  errors.value = validateApplication(payload)
  if (!payload.subject_id) errors.value.subject_id = '请从登记列表选择飞书个人主体。'
  if (Object.keys(errors.value).length) return false
  await session.change((csrf) => adminApi.apply(payload, csrf, signal), signal, 'applyGrant')
}
</script>

<template>
  <ActionDialog
    v-model:open="open"
    title="发起对象授权申请"
    description="从已登记的个人主体中选择用户。网关将用该用户的 open_id 发起飞书审批，通过后才开通权限。群授权请通过 Agent 申请。"
    submit-label="提交申请"
    :submit="save"
    @saved="emit('saved')"
  >
    <div class="grid gap-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <p class="text-sm font-medium">
          飞书个人主体 <span class="text-destructive" aria-hidden="true">*</span>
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
        label="已登记的飞书个人主体"
        empty="没有可选的个人主体。请先在飞书主体管理中登记用户的 open_id。"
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
        hint="使用后端配置的飞书 OA 应用。"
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
