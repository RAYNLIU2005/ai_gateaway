<script setup lang="ts">
import { computed, reactive, ref, shallowRef, watch } from 'vue'
import { Plus, Search } from '@lucide/vue'
import { RouterLink, useRoute } from 'vue-router'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import DetailState from '@/components/DetailState.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import GrantedSubjectObjects from '@/components/GrantedSubjectObjects.vue'
import RegexGrantRules from '@/components/RegexGrantRules.vue'
import DirectObjectGrantForm from '@/components/DirectObjectGrantForm.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import RecordLink from '@/components/RecordLink.vue'
import { Button } from '@/components/ui/button'
import { adminApi } from '@/lib/api'
import type {
  CreateFeishuSubject,
  DirectGrantResult,
  FeishuSubject,
  SharedPersonalBinding,
  GroupParticipant,
  Page,
  SubjectType,
} from '@/lib/contracts'
import {
  displayTime,
  feishuSubjectDisplayName,
  feishuSubjectNameLabel,
  subjectLabels,
} from '@/lib/display'
import { may, session } from '@/lib/session'
import { useRecordDetail } from '@/lib/use-record-detail'
import { usePage } from '@/lib/use-page'
import { limits, requiredFields, scopeErrors, type FieldErrors } from '@/lib/validation'

const columns: Column<FeishuSubject>[] = [
  { key: 'subject_type', title: '主体类型', value: (row) => subjectLabels[row.subject_type] },

  { key: 'name', title: '用户名 / 群聊名称', value: feishuSubjectDisplayName },
  { key: 'active_objects', title: '有效授权对象', value: (r) => r.active_objects ?? '—' },
  {
    key: 'last_request_at',
    title: '最近请求',
    value: (r) => displayTime(r.last_request_at ?? null),
  },
]
const group = shallowRef<FeishuSubject>()
const offset = ref(0)
function viewParticipants(item: FeishuSubject) {
  offset.value = 0
  group.value = item
}
const participants = shallowRef<Page<GroupParticipant>>()
const participantError = shallowRef<unknown>()
const retry = ref(0)
watch(session.identity, () => {
  group.value = undefined
})
watch([group, offset, retry], async ([subject, start], _, cleanup) => {
  participants.value = undefined
  participantError.value = null
  if (!subject) return
  const controller = new AbortController()
  const signal = controller.signal
  cleanup(() => controller.abort())
  try {
    const result = await session.read(
      () => adminApi.participants(subject.subject_id, start, signal),
      signal,
    )
    if (!signal.aborted) participants.value = result
  } catch (error) {
    if (!signal.aborted) participantError.value = error
  }
})
const shared = useRecordDetail('shared-personal-access')
const {
  item: sharedAccess,
  isOpen: sharedOpen,
  loading: sharedLoading,
  fault: sharedFault,
} = shared
const sharedName = ref('')
const sharedStatus: Record<SharedPersonalBinding['status'], string> = {
  enabled: '已启用',
  disabled: '已停用',
}
function viewShared(row: FeishuSubject) {
  sharedName.value = feishuSubjectDisplayName(row)
  shared.open(row.subject_id)
}
const route = useRoute()
const recordId = computed(() =>
  typeof route.query.record_id === 'string' ? route.query.record_id : undefined,
)
const filter = ref<SubjectType | ''>('')
const linkedType = computed(() => {
  const type = route.query.subject_type
  return type === 'group' || type === 'person' ? type : undefined
})
const keyword = ref('')
const appliedKeyword = ref('')
const records = usePage('feishu-subjects', {
  subjectType: () => (recordId.value ? linkedType.value : filter.value || undefined),
  subjectSearch: () => (recordId.value ? '' : appliedKeyword.value),
  recordId,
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
const refreshTarget = shallowRef<FeishuSubject | null>(null)
const refreshOpen = ref(false)
const initial = (): CreateFeishuSubject => ({ subject_type: 'group', subject_id: '', name: '' })
const form = reactive(initial())
const errors = ref<FieldErrors>({})
const notice = ref('')

function selectType(value: SubjectType | '') {
  filter.value = value
  search()
}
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
function directlyGranted({ created, existing, audit_event_id }: DirectGrantResult) {
  notice.value = `已新增 ${created} 项对象授权，${existing} 项已生效，无需重复授权。`
  if (audit_event_id) notice.value += ` · 审计事件 ${audit_event_id}`
}

async function save(signal: AbortSignal) {
  const { subject_type, subject_id, name } = form
  const row = editing.value
  errors.value = {
    ...requiredFields({ name: [name, feishuSubjectNameLabel(subject_type), limits.name] }),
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
function startRefresh(row: FeishuSubject) {
  refreshTarget.value = row
  notice.value = ''
  refreshOpen.value = true
}
async function refreshName(signal: AbortSignal) {
  const row = refreshTarget.value
  if (!row) return false
  const result = await session.change(
    (csrf) => adminApi.refreshFeishuSubjectName(row.subject_type, row.subject_id, csrf, signal),
    signal,
    'manageFeishuSubjects',
  )
  if (!signal.aborted) notice.value = `飞书名称已核对：${feishuSubjectDisplayName(result)}`
}

function saved() {
  notice.value = editing.value ? '名称已更新。' : '飞书主体已登记。'
  void records.reload()
}
</script>

<template>
  <PageTitle
    eyebrow="访问管理"
    title="群与个人"
    description="登记身份后，仍需单独授予数据访问权限。"
  >
    <template v-if="writable" #actions>
      <Button @click="start(null)"><Plus aria-hidden="true" />登记主体</Button>
    </template>
  </PageTitle>
  <p
    v-if="notice"
    role="status"
    class="rounded-lg border bg-accent px-4 py-3 text-sm text-accent-foreground"
  >
    {{ notice }}
  </p>
  <nav v-if="!recordId" class="console-tabs" aria-label="主体类型">
    <Button
      v-for="option in [
        { value: '', label: '全部' },
        { value: 'group', label: '飞书群' },
        { value: 'person', label: '个人' },
      ] as const"
      :key="option.value"
      :aria-pressed="filter === option.value"
      variant="ghost"
      @click="selectType(option.value)"
      >{{ option.label }}</Button
    >
  </nav>
  <form
    v-if="!recordId"
    class="data-panel grid gap-2 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end"
    role="search"
    aria-label="飞书主体检索"
    @submit.prevent="search"
  >
    <FieldControl
      v-model="keyword"
      name="subject-keyword"
      label="关键词"
      type="search"
      placeholder="名称或主体 ID"
      autocomplete="off"
      :maxlength="128"
    />
    <div class="flex flex-wrap items-center gap-2 sm:col-span-2 lg:col-span-1">
      <Button type="submit"><Search aria-hidden="true" />搜索</Button>
      <Button
        type="button"
        variant="ghost"
        :disabled="!keyword && !appliedKeyword"
        @click="clearKeyword"
        >重置</Button
      >
    </div>
  </form>
  <section v-if="recordId && records.page.value?.items[0]" class="console-panel">
    <h2 class="text-lg font-semibold">
      {{ feishuSubjectDisplayName(records.page.value.items[0]) }}
    </h2>
    <p class="mb-4 text-sm text-muted-foreground">主体 ID {{ recordId }}</p>
    <div
      class="mb-4 flex flex-wrap gap-2"
      v-for="item in records.page.value.items"
      :key="item.subject_id"
    >
      <Button
        v-if="item.subject_type === 'group' && may('readParticipants')"
        size="sm"
        variant="outline"
        @click="viewParticipants(item)"
        >群内触发人</Button
      >
      <Button
        size="sm"
        variant="outline"
        :aria-label="`查看 ${feishuSubjectDisplayName(item)} 的已授权对象`"
        @click="viewGrants(item)"
      >
        已授权对象
      </Button>
      <Button
        v-if="item.subject_type === 'person'"
        size="sm"
        variant="outline"
        :aria-label="`查看 ${feishuSubjectDisplayName(item)} 的跨应用权限`"
        @click="viewShared(item)"
        >跨应用权限</Button
      >
      <Button
        v-if="canDirectGrant"
        size="sm"
        variant="default"
        :aria-label="`为 ${feishuSubjectDisplayName(item)} 授权对象`"
        @click="startDirectGrant(item)"
        >对象授权</Button
      >
      <Button
        size="sm"
        variant="outline"
        :aria-label="`查看 ${feishuSubjectDisplayName(item)} 的正则授权`"
        @click="viewRegexRules(item)"
        >正则授权</Button
      >
      <Button v-if="writable" size="sm" variant="outline" @click="startRefresh(item)">
        从飞书刷新名称
      </Button>
      <Button
        v-if="writable"
        size="sm"
        variant="ghost"
        :aria-label="`编辑主体 ${feishuSubjectDisplayName(item)}`"
        @click="start(item)"
        >改名</Button
      >
    </div>
    <nav class="console-tabs">
      <RouterLink class="console-link" :to="{ name: 'feishu-subjects' }">返回主体列表</RouterLink>
      <RouterLink
        class="console-link"
        :to="{
          name: 'sql-requests',
          query: { subject_key: recordId, chat_type: linkedType === 'group' ? 'group' : 'p2p' },
        }"
        >执行记录</RouterLink
      >
      <RouterLink
        class="console-link"
        :to="{ name: 'approvals', query: { subject_id: recordId, subject_type: linkedType } }"
        >关联审批</RouterLink
      >
      <RouterLink
        class="console-link"
        :to="{
          name: 'permission-history',
          query: { subject_id: recordId, subject_type: linkedType },
        }"
        >变更历史</RouterLink
      >
    </nav>
  </section>
  <DataTable
    v-if="!recordId || !records.page.value?.items.length"
    label="已登记的飞书主体"
    empty="没有符合条件的飞书主体。"
    :source="records"
    :columns="columns"
    :item-key="(row) => `${row.subject_type}:${row.subject_id}`"
  >
    <template v-if="recordId" #toolbar>
      <RecordLink :to="{ name: 'feishu-subjects', query: {} }" text="显示全部记录" />
    </template>
    <template #actions="{ item }">
      <RouterLink
        class="console-link"
        v-if="!recordId"
        :to="{
          name: 'feishu-subjects',
          query: { record_id: item.subject_id, subject_type: item.subject_type },
        }"
        >查看详情 →</RouterLink
      >
    </template>
  </DataTable>
  <RecordSheet
    :open="!!group"
    title="群内触发人"
    :description="(group?.name ?? '') + ' · 仅包含向网关发起过请求的用户，按应用区分。'"
    @update:open="
      (value) => {
        if (!value) group = undefined
      }
    "
  >
    <DetailState
      :loading="!participants && !participantError"
      :error="participantError"
      @retry="retry++"
    />
    <template v-if="participants">
      <p>共 {{ participants.total }} 条记录</p>
      <article
        v-for="person in participants.items"
        :key="person.app_id + ':' + person.open_id"
        class="grid gap-1 rounded-lg border p-4 text-sm break-all"
      >
        <strong>{{ person.name || '未获取姓名' }}</strong>
        <span>应用 {{ person.app_id }}</span
        ><span>Open ID {{ person.open_id }}</span>
        <span>Union ID {{ person.union_id || '—' }}</span>
        <span>首次触发 {{ displayTime(person.first_seen_at) }}</span>
        <span>最近触发 {{ displayTime(person.last_seen_at) }}</span>
      </article>
      <div v-if="participants.total > 25" class="flex gap-2">
        <Button :disabled="offset === 0" @click="offset -= 25">上一页</Button>
        <Button :disabled="offset + 25 >= participants.total" @click="offset += 25">下一页</Button>
      </div>
    </template>
  </RecordSheet>
  <RecordSheet
    :open="sharedOpen"
    wide
    title="跨应用个人权限"
    :description="`${sharedName} · 只读查看通过 Union ID 关联的应用内身份。`"
    @update:open="(value) => !value && shared.close()"
  >
    <DetailState :loading="sharedLoading" :error="sharedFault" @retry="shared.reload()" />
    <p v-if="sharedAccess && !sharedAccess.items.length" class="rounded-lg border p-4 text-sm">
      此个人主体尚未配置跨应用身份映射，仍按原应用单独判定。
    </p>
    <ul v-else-if="sharedAccess" class="grid gap-3" aria-label="跨应用身份绑定">
      <li
        v-for="binding in sharedAccess.items"
        :key="`${binding.app_id}:${binding.open_id}`"
        class="grid gap-2 rounded-lg border p-4 text-sm"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <strong>应用身份</strong>
          <span>{{ sharedStatus[binding.status] }}</span>
        </div>
        <dl class="grid gap-1 break-all">
          <div>
            <dt class="inline text-muted-foreground">应用：</dt>
            <dd class="inline font-mono">{{ binding.app_id }}</dd>
          </div>
          <div>
            <dt class="inline text-muted-foreground">应用内身份：</dt>
            <dd class="inline font-mono">{{ binding.open_id }}</dd>
          </div>
          <div>
            <dt class="inline text-muted-foreground">飞书 Union ID：</dt>
            <dd class="inline font-mono">{{ binding.union_id }}</dd>
          </div>
          <div>
            <dt class="inline text-muted-foreground">核验：</dt>
            <dd class="inline">飞书 Union ID · {{ displayTime(binding.verified_at) }}</dd>
          </div>
        </dl>
      </li>
    </ul>
    <p class="text-sm text-muted-foreground">
      会话最后发言时间尚未接入网关，不以 SQL 请求时间代替。
    </p>
  </RecordSheet>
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
    v-if="writable && refreshTarget"
    v-model:open="refreshOpen"
    title="从飞书刷新名称"
    :description="`${feishuSubjectDisplayName(refreshTarget)} · 读取飞书当前名称并更新主体档案。`"
    submit-label="刷新名称"
    :submit="refreshName"
    @saved="records.reload()"
  />
  <ActionDialog
    v-if="writable"
    v-model:open="open"
    :title="editing ? `修改${feishuSubjectNameLabel(editing.subject_type)}` : '登记飞书主体'"
    :description="
      editing
        ? `${subjectLabels[editing.subject_type]} · ${editing.subject_id}`
        : '填写可信 Agent 提供的群 chat_id 或个人 union_id。'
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
      :label="feishuSubjectNameLabel(form.subject_type)"
      :error="errors.name"
      required
    />
  </ActionDialog>
</template>
