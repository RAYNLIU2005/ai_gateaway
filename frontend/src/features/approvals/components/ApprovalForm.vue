<script setup lang="ts">
import { computed, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import ActionDialog from '../../../components/ActionDialog.vue'
import DataTable, { type Column } from '../../../components/DataTable.vue'
import FieldControl from '../../../components/FieldControl.vue'
import ErrorNotice from '../../../components/ErrorNotice.vue'
import { adminApi } from '@/lib/api'
import type {
  Application,
  FeishuSubject,
  ObjectRef,
  RegistryObject,
  RegexApprovalInput,
  RegexGrantOptions,
  RegexGrantPreview,
  Page,
  SubjectType,
} from '@/lib/contracts'
import { kindLabel } from '@/lib/display'
import { session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import {
  limits,
  objectKey,
  requiredFields,
  objectLabel,
  validateApplication,
  type FieldErrors,
} from '@/lib/validation'

const open = defineModel<boolean>('open', { required: true })
type ApprovalMode = 'objects' | 'regex'
const props = defineProps<{ initialMode?: ApprovalMode; initialSubject?: FeishuSubject }>()
const emit = defineEmits<{ saved: [mode: ApprovalMode] }>()
const mode = ref<ApprovalMode>('objects')
const subjectKind = ref<SubjectType>('person')
const form = reactive({ app_id: '', schema: '', pattern: '', reason: '' })
const options = shallowRef<RegexGrantOptions | null>(null)
const preview = shallowRef<Page<RegexGrantPreview> | null>(null)
const previewBusy = ref(false)
const previewError = shallowRef<unknown>(null)
let previewController: AbortController | undefined
onScopeDispose(() => previewController?.abort())
const subject = shallowRef<FeishuSubject | null>(null)
const selectingSubject = ref(false)
const objects = ref<ObjectRef[]>([])
const errors = ref<FieldErrors>({})
const subjectRecords = usePage('feishu-subjects', {
  limit: 10,
  enabled: computed(() => open.value && selectingSubject.value),
  subjectType: computed(() => (mode.value === 'regex' ? subjectKind.value : 'person')),
})
const registry = usePage('objects', {
  limit: 10,
  enabled: computed(() => open.value && mode.value === 'objects'),
})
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
  mode.value = props.initialMode ?? 'objects'
  subjectKind.value = props.initialSubject?.subject_type ?? 'person'
  Object.assign(form, { app_id: '', schema: '', pattern: '', reason: '' })
  subject.value = props.initialSubject?.subject_type === 'person' ? props.initialSubject : null
  selectingSubject.value = false
  objects.value = []
  errors.value = {}
}
watch(open, (value) => {
  if (value) reset()
})
watch([mode, subjectKind], () => {
  const allowedType = mode.value === 'regex' ? subjectKind.value : 'person'
  subject.value = props.initialSubject?.subject_type === allowedType ? props.initialSubject : null
  selectingSubject.value = false
  errors.value = {}
})
watch([open, mode], ([visible, type], _, onCleanup) => {
  options.value = null
  if (!visible || type !== 'regex') return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  void session
    .read(() => adminApi.regexGrantOptions(controller.signal), controller.signal)
    .then((data) => {
      if (controller.signal.aborted) return
      options.value = data
      form.app_id = data.app_id ?? ''
    })
    .catch((error: unknown) => {
      if (!controller.signal.aborted) previewError.value = error
    })
})
watch([open, mode, subject, () => form.app_id, () => form.schema, () => form.pattern], () => {
  previewController?.abort()
  preview.value = null
  previewError.value = null
  previewBusy.value = false
})
function chooseSubject(row: FeishuSubject) {
  if (row.subject_type !== (mode.value === 'regex' ? subjectKind.value : 'person')) return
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
function regexPayload(): RegexApprovalInput | null {
  errors.value = requiredFields({
    app_id: [form.app_id, '应用 ID', limits.id],
    schema: [form.schema, 'Schema', 63],
    pattern: [form.pattern, '对象名正则', 256],
  })
  if (!subject.value) errors.value.subject_id = '请从登记列表选择飞书主体。'
  if (!subject.value || Object.keys(errors.value).length) return null
  return {
    subject_type: subject.value.subject_type,
    subject_id: subject.value.subject_id,
    app_id: form.app_id,
    schema: form.schema,
    pattern: form.pattern,
    reason: form.reason.trim(),
  }
}
async function showPreview() {
  const payload = regexPayload()
  if (!payload) return
  previewController?.abort()
  const controller = new AbortController()
  previewController = controller
  preview.value = null
  previewBusy.value = true
  previewError.value = null
  try {
    const { app_id, schema, pattern } = payload
    const data = await session.change(
      (csrf) =>
        adminApi.previewRegexGrants(
          payload,
          { app_id, schema, pattern },
          0,
          csrf,
          controller.signal,
        ),
      controller.signal,
      'applyGrant',
    )
    if (!controller.signal.aborted) preview.value = data
  } catch (error) {
    if (!controller.signal.aborted) previewError.value = error
  } finally {
    if (previewController === controller) previewBusy.value = false
  }
}
async function save(signal: AbortSignal) {
  if (mode.value === 'regex') {
    const payload = regexPayload()
    if (!payload) return false
    Object.assign(
      errors.value,
      requiredFields({ reason: [payload.reason, '申请理由', limits.reason] }),
    )
    if (!preview.value) errors.value.pattern = '请先预览匹配范围。'
    if (Object.keys(errors.value).length) return false
    await session.change((csrf) => adminApi.applyRegex(payload, csrf, signal), signal, 'applyGrant')
    return
  }
  const payload: Application = {
    subject_type: 'person',
    app_id: form.app_id.trim(),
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
    title="发起授权申请"
    description="提交后由网关推送飞书 OA，审批通过前不授权。按对象提交仅支持后台个人申请。"
    submit-label="提交申请"
    :submit="save"
    @saved="emit('saved', mode)"
  >
    <FieldControl name="approval-mode" label="申请类型">
      <template #default="{ id }">
        <select :id="id" v-model="mode" class="field-select">
          <option value="objects">按对象</option>
          <option value="regex">按正则</option>
        </select>
      </template>
    </FieldControl>
    <FieldControl v-if="mode === 'regex'" name="approval-subject-type" label="主体类型">
      <template #default="{ id }">
        <select :id="id" v-model="subjectKind" class="field-select">
          <option value="person">个人</option>
          <option value="group">群组</option>
        </select>
      </template>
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
        empty="没有可选主体。请先在飞书主体管理中登记。"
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
    <FieldControl
      v-model="form.app_id"
      name="approval-app"
      :readonly="mode === 'regex'"
      label="应用 ID"
      :error="errors.app_id"
      hint="使用后端配置的飞书 OA 应用。"
      required
    />
    <div v-if="mode === 'regex'" class="grid gap-3">
      <p v-if="options && !options.app_id" class="text-sm text-muted-foreground">
        正则 OA 未启用，或审批应用没有有效令牌。
      </p>
      <FieldControl name="approval-regex-schema" label="Schema" :error="errors.schema" required>
        <template #default="{ id }">
          <select :id="id" v-model="form.schema" class="field-select">
            <option value="">请选择</option>
            <option v-for="schema in options?.schemas ?? []" :key="schema" :value="schema">
              {{ schema }}
            </option>
          </select>
        </template>
      </FieldControl>
      <FieldControl
        v-model="form.pattern"
        name="approval-regex-pattern"
        label="对象名正则"
        :error="errors.pattern"
        placeholder="^sales_[0-9]{4}$"
        :maxlength="256"
        required
      />
      <p class="text-sm text-muted-foreground">
        审批范围包含当前及未来匹配的对象。群组后台申请使用最近一次合格成功查询的成员代提。
      </p>
      <div>
        <Button
          type="button"
          variant="outline"
          :disabled="previewBusy || !options?.app_id"
          @click="showPreview"
          >预览匹配</Button
        >
      </div>
      <ErrorNotice v-if="previewError" :error="previewError" />
      <div v-if="preview" aria-live="polite" class="text-sm">
        当前匹配 {{ preview.total }} 个对象<span v-if="preview.total > preview.items.length"
          >（显示前 {{ preview.items.length }} 个）</span
        >。
        <ul v-if="preview.items.length" class="list-inside list-disc break-all">
          <li v-for="item in preview.items" :key="item.object_name">
            <code>{{ item.object_name }}</code>
          </li>
        </ul>
      </div>
    </div>
    <div
      v-else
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
