<script setup lang="ts">
import { computed, reactive, ref, shallowRef } from 'vue'
import { Plus, Search } from '@lucide/vue'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import GrantedSubjectObjects from '@/components/GrantedSubjectObjects.vue'
import RegexGrantRules from '@/components/RegexGrantRules.vue'
import DirectObjectGrantForm from '@/components/DirectObjectGrantForm.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import { Button } from '@/components/ui/button'
import { adminApi } from '@/lib/api'
import type {
  CreateFeishuSubject,
  DirectGrantResult,
  FeishuSubject,
  SubjectType,
} from '@/lib/contracts'
import { displayTime, subjectLabels } from '@/lib/display'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { limits, requiredFields, scopeErrors, type FieldErrors } from '@/lib/validation'

const columns: Column<FeishuSubject>[] = [
  { key: 'subject_type', title: '主体类型', value: (row) => subjectLabels[row.subject_type] },
  { key: 'subject_id', title: '飞书主体 ID', mono: true, value: (row) => row.subject_id },
  { key: 'name', title: '名称', value: (row) => row.name },
  { key: 'created_at', title: '创建时间', value: (row) => displayTime(row.created_at) },
  { key: 'updated_at', title: '更新时间', value: (row) => displayTime(row.updated_at) },
]
const filter = ref<SubjectType | ''>('')
const keyword = ref('')
const appliedKeyword = ref('')
const records = usePage('feishu-subjects', {
  subjectType: () => filter.value || undefined,
  subjectSearch: appliedKeyword,
})
const canDirectGrant = computed(() => may('directGrant'))
const grantTarget = shallowRef<FeishuSubject | null>(null)
const grantOpen = ref(false)
const viewedSubject = shallowRef<FeishuSubject | null>(null)
const viewedGrantsOpen = ref(false)
const regexSubject = shallowRef<FeishuSubject | null>(null)
const regexOpen = ref(false)
const writable = computed(() => may('manageFeishuSubjects'))
const open = ref(false)
const editing = shallowRef<FeishuSubject | null>(null)
const initial = (): CreateFeishuSubject => ({ subject_type: 'group', subject_id: '', name: '' })
const form = reactive(initial())
const errors = ref<FieldErrors>({})
const notice = ref('')

function search() {
  appliedKeyword.value = keyword.value.trim()
}
function clearKeyword() {
  keyword.value = ''
  search()
}

function start(row: FeishuSubject | null) {
  editing.value = row
  Object.assign(form, row ?? initial())
  errors.value = {}
  notice.value = ''
  open.value = true
}

function viewGrants(row: FeishuSubject) {
  viewedSubject.value = row
  viewedGrantsOpen.value = true
}
function viewRegexRules(row: FeishuSubject) {
  regexSubject.value = row
  regexOpen.value = true
}
function startDirectGrant(row: FeishuSubject) {
  grantTarget.value = row
  notice.value = ''
  grantOpen.value = true
}
function directlyGranted({ created, existing }: DirectGrantResult) {
  notice.value = `已新增 ${created} 项对象授权，${existing} 项已生效，无需重复授权。`
}

async function save(signal: AbortSignal) {
  const { subject_type, subject_id, name } = form
  const row = editing.value
  errors.value = {
    ...requiredFields({ name: [name, '名称', limits.name] }),
    ...(!row ? scopeErrors({ subject_id: [subject_id, '飞书主体 ID'] }) : {}),
  }
  if (Object.keys(errors.value).length) return false
  await session.change(
    (csrf) =>
      row
        ? adminApi.updateFeishuSubject(
            row.subject_type,
            row.subject_id,
            { name: name.trim() },
            csrf,
            signal,
          )
        : adminApi.createFeishuSubject(
            { subject_type, subject_id: subject_id.trim(), name: name.trim() },
            csrf,
            signal,
          ),
    signal,
    'manageFeishuSubjects',
  )
}
function saved() {
  notice.value = editing.value ? '名称已更新。' : '飞书主体已登记。'
  void records.reload()
}
</script>

<template>
  <PageTitle
    eyebrow="权限与审批"
    title="飞书主体管理"
    description="统一登记飞书群和个人。登记主体不会授予对象访问权限。"
  >
    <template v-if="writable" #actions>
      <Button @click="start(null)"><Plus aria-hidden="true" />登记飞书主体</Button>
    </template>
  </PageTitle>
  <p
    v-if="notice"
    role="status"
    class="rounded-lg border bg-accent px-4 py-3 text-sm text-accent-foreground"
  >
    {{ notice }}
  </p>
  <form
    class="data-panel grid gap-3 p-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)] lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_auto] lg:items-end"
    role="search"
    aria-label="飞书主体检索"
    @submit.prevent="search"
  >
    <FieldControl name="subject-type-filter" label="主体类型">
      <template #default="{ id }">
        <select :id="id" v-model="filter" class="field-select">
          <option value="">全部</option>
          <option v-for="(label, value) in subjectLabels" :key="value" :value="value">
            {{ label }}
          </option>
        </select>
      </template>
    </FieldControl>
    <FieldControl
      v-model="keyword"
      name="subject-keyword"
      label="关键词"
      type="search"
      placeholder="主体名称或飞书主体 ID"
      autocomplete="off"
      :maxlength="128"
    />
    <div class="flex flex-wrap items-center gap-2 sm:col-span-2 lg:col-span-1">
      <Button type="submit" variant="outline"><Search aria-hidden="true" />搜索</Button>
      <Button
        type="button"
        variant="ghost"
        :disabled="!keyword && !appliedKeyword"
        @click="clearKeyword"
        >清除关键词</Button
      >
    </div>
  </form>
  <DataTable
    label="已登记的飞书主体"
    empty="没有符合条件的飞书主体。"
    :source="records"
    :columns="columns"
    :item-key="(row) => `${row.subject_type}:${row.subject_id}`"
  >
    <template #actions="{ item }">
      <Button
        size="sm"
        variant="outline"
        :aria-label="`查看 ${item.name} 的已授权对象`"
        @click="viewGrants(item)"
      >
        已授权对象
      </Button>
      <Button
        v-if="canDirectGrant"
        size="sm"
        variant="outline"
        :aria-label="`为 ${item.name} 授权对象`"
        @click="startDirectGrant(item)"
        >对象授权</Button
      >
      <Button
        size="sm"
        variant="outline"
        :aria-label="`查看 ${item.name} 的正则授权`"
        @click="viewRegexRules(item)"
        >正则授权</Button
      >
      <Button
        v-if="writable"
        size="sm"
        variant="ghost"
        :aria-label="`编辑主体 ${item.name}`"
        @click="start(item)"
        >改名</Button
      >
    </template>
  </DataTable>
  <GrantedSubjectObjects
    v-if="viewedSubject"
    v-model:open="viewedGrantsOpen"
    :subject="viewedSubject"
  />
  <RegexGrantRules v-if="regexSubject" v-model:open="regexOpen" :subject="regexSubject" />
  <DirectObjectGrantForm
    v-if="canDirectGrant && grantTarget"
    v-model:open="grantOpen"
    :subject="grantTarget"
    @saved="directlyGranted"
  />
  <ActionDialog
    v-if="writable"
    v-model:open="open"
    :title="editing ? '修改主体名称' : '登记飞书主体'"
    :description="
      editing
        ? `${subjectLabels[editing.subject_type]} · ${editing.subject_id}`
        : '填写可信 Agent 提供的群 ID 或个人 Open ID。'
    "
    :submit-label="editing ? '保存名称' : '登记'"
    :submit="save"
    @saved="saved"
  >
    <FieldControl v-if="!editing" name="subject-type" label="主体类型" required>
      <template #default="{ id }">
        <select :id="id" v-model="form.subject_type" class="field-select">
          <option v-for="(label, value) in subjectLabels" :key="value" :value="value">
            {{ label }}
          </option>
        </select>
      </template>
    </FieldControl>
    <FieldControl
      v-if="!editing"
      v-model="form.subject_id"
      name="subject-id"
      label="飞书主体 ID"
      :error="errors.subject_id"
      required
    />
    <FieldControl
      v-model="form.name"
      name="subject-name"
      label="名称"
      :error="errors.name"
      required
    />
  </ActionDialog>
</template>
