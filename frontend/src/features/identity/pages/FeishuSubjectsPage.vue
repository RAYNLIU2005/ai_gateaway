<script setup lang="ts">
import { computed, reactive, ref, shallowRef, watch } from 'vue'
import { Plus, Search } from '@lucide/vue'
import { RouterLink, useRoute } from 'vue-router'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import DetailState from '@/components/DetailState.vue'
import ApprovalForm from '@/features/approvals/components/ApprovalForm.vue'
import FeishuSubjectActivity from '@/features/identity/components/FeishuSubjectActivity.vue'
import GrantedSubjectObjects from '@/features/authorization/components/GrantedSubjectObjects.vue'
import RegexGrantRules from '@/features/authorization/components/RegexGrantRules.vue'
import DirectObjectGrantForm from '@/features/authorization/components/DirectObjectGrantForm.vue'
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
  { key: 'name', title: '主体名称', value: feishuSubjectDisplayName },
  { key: 'subject_type', title: '类型', value: (row) => subjectLabels[row.subject_type] },
  { key: 'subject_id', title: '主体 ID', mono: true, value: (row) => row.subject_id },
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
const { item: sharedAccess, loading: sharedLoading, fault: sharedFault } = shared
const sharedStatus: Record<SharedPersonalBinding['status'], string> = {
  enabled: '已启用',
  disabled: '已停用',
}
function viewShared(row: FeishuSubject) {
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
const subject = computed(() => (recordId.value ? records.page.value?.items[0] : undefined))
const tabNames = {
  overview: '概览',
  permissions: '有效权限',
  regex: '正则规则',
  identity: '身份绑定',
  requests: '执行记录',
  approvals: '审批记录',
  history: '变更历史',
} as const
const tab = computed<keyof typeof tabNames>(() => {
  const key = route.query.tab
  return typeof key === 'string' && Object.hasOwn(tabNames, key)
    ? (key as keyof typeof tabNames)
    : 'overview'
})
const identityTab = computed(() =>
  subject.value?.subject_type === 'group'
    ? may('readParticipants')
      ? '群内触发人'
      : '身份说明'
    : '身份绑定',
)
watch(
  [tab, subject],
  ([active, row]) => {
    group.value = undefined
    shared.close()
    if (active !== 'identity' || !row) return
    if (row.subject_type === 'person') viewShared(row)
    if (row.subject_type === 'group' && may('readParticipants')) viewParticipants(row)
  },
  { immediate: true },
)
const applyOpen = ref(false)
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

function startDirectGrant(row: FeishuSubject) {
  grantTarget.value = row
  notice.value = ''
  grantOpen.value = true
}
function directlyGranted({ created, existing, audit_event_id }: DirectGrantResult) {
  void records.reload()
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
    :title="subject ? feishuSubjectDisplayName(subject) : '群与个人'"
    :description="subject?.subject_id ?? '登记身份后，仍需单独授予数据访问权限。'"
  >
    <template v-if="recordId" #back>
      <RouterLink class="console-back" :to="{ name: 'feishu-subjects' }">‹ 返回主体列表</RouterLink>
    </template>
    <template v-if="subject" #badge
      ><span class="console-detail-tag">{{
        subject.subject_type === 'group' ? '飞书群' : '个人'
      }}</span></template
    >
    <template v-if="writable || (subject && may('applyGrant'))" #actions>
      <template v-if="subject">
        <Button v-if="writable" variant="outline" @click="start(subject)">编辑名称</Button>
        <Button v-if="writable" variant="outline" @click="startRefresh(subject)"
          >从飞书刷新名称</Button
        >
        <Button v-if="canDirectGrant" @click="startDirectGrant(subject)"
          ><Plus aria-hidden="true" />新增授权</Button
        >
        <Button
          v-else-if="may('applyGrant') && subject.subject_type === 'person'"
          @click="applyOpen = true"
          >申请授权</Button
        >
      </template>
      <Button v-else-if="!recordId && writable" @click="start(null)"
        ><Plus aria-hidden="true" />登记主体</Button
      >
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
  <nav v-if="subject" class="console-tabs console-detail-tabs" aria-label="主体详情">
    <RouterLink
      v-for="(name, key) in tabNames"
      :key="key"
      :aria-current="tab === key ? 'page' : undefined"
      :to="{
        name: 'feishu-subjects',
        query: {
          record_id: subject.subject_id,
          subject_type: subject.subject_type,
          tab: key === 'overview' ? undefined : key,
        },
      }"
      >{{ key === 'identity' ? identityTab : name }}</RouterLink
    >
  </nav>
  <FeishuSubjectActivity
    v-if="
      subject &&
      (tab === 'overview' || tab === 'requests' || tab === 'approvals' || tab === 'history')
    "
    :subject="subject"
    :tab="tab"
  />
  <GrantedSubjectObjects v-if="subject && tab === 'permissions'" :subject="subject" />
  <RegexGrantRules v-if="subject && tab === 'regex'" :subject="subject" />
  <section v-if="subject && tab === 'identity'" class="console-panel space-y-4">
    <h2 class="text-base font-semibold">{{ identityTab }}</h2>
    <template v-if="subject.subject_type === 'group'">
      <template v-if="may('readParticipants')">
        <p class="console-note">仅展示向网关发起过请求的用户，按应用区分。</p>
        <DetailState
          :loading="!participants && !participantError"
          :error="participantError"
          @retry="retry++"
        />
        <template v-if="participants">
          <p v-if="!participants.items.length" class="console-empty">暂无群内触发记录</p>
          <div v-else class="overflow-x-auto">
            <table class="console-table" aria-label="群内触发人">
              <thead>
                <tr>
                  <th>触发人</th>
                  <th>执行应用</th>
                  <th>应用内身份</th>
                  <th>最近请求</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="person in participants.items"
                  :key="person.app_id + ':' + person.open_id"
                >
                  <td>
                    <RouterLink
                      v-if="person.union_id"
                      class="console-link"
                      :to="{
                        name: 'feishu-subjects',
                        query: { record_id: person.union_id, subject_type: 'person' },
                      }"
                      >{{ person.name || '未获取姓名' }}</RouterLink><span v-else>{{
                      person.name || '未获取姓名'
                    }}</span>
                  </td>
                  <td>
                    <RouterLink
                      class="console-link"
                      :to="{ name: 'gateway-apps', query: { app_id: person.app_id } }"
                      >{{ person.app_id }}</RouterLink
                    >
                  </td>
                  <td>{{ person.open_id }}</td>
                  <td>{{ displayTime(person.last_seen_at) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-if="participants.total > 25" class="flex gap-2">
            <Button variant="outline" :disabled="offset === 0" @click="offset -= 25">上一页</Button>
            <Button
              variant="outline"
              :disabled="offset + 25 >= participants.total"
              @click="offset += 25"
              >下一页</Button
            >
          </div>
        </template>
      </template>
      <p v-else class="console-note">当前角色不可读取群内触发人。</p>
    </template>
    <template v-else>
      <p class="console-note">经服务端核验后，应用内 Open ID 映射到同一个 Union ID。</p>
      <DetailState :loading="sharedLoading" :error="sharedFault" @retry="shared.reload()" />
      <template v-if="sharedAccess">
        <p v-if="!sharedAccess.items.length" class="console-empty">
          此个人主体暂无跨应用身份绑定。
        </p>
        <div v-else class="overflow-x-auto">
          <table class="console-table" aria-label="跨应用身份绑定">
            <thead>
              <tr>
                <th>应用</th>
                <th>应用内身份</th>
                <th>个人授权键</th>
                <th>状态</th>
                <th>核验时间</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="binding in sharedAccess.items"
                :key="binding.app_id + ':' + binding.open_id"
              >
                <td>
                  <RouterLink
                    class="console-link"
                    :to="{ name: 'gateway-apps', query: { app_id: binding.app_id } }"
                    >{{ binding.app_id }}</RouterLink
                  >
                </td>
                <td>{{ binding.open_id }}</td>
                <td>{{ binding.union_id }}</td>
                <td>{{ sharedStatus[binding.status] }}</td>
                <td>{{ displayTime(binding.verified_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </template>
  </section>
  <DataTable
    v-if="!subject"
    label="已登记的飞书主体"
    empty="没有符合条件的飞书主体。"
    :source="records"
    :columns="columns"
    :item-key="(row) => `${row.subject_type}:${row.subject_id}`"
  >
    <template v-if="recordId" #toolbar>
      <RecordLink :to="{ name: 'feishu-subjects', query: {} }" text="显示全部记录" />
    </template>
    <template #cell="{ column, item }">
      <RouterLink
        v-if="column.key === 'name'"
        class="console-link"
        :to="{
          name: 'feishu-subjects',
          query: { record_id: item.subject_id, subject_type: item.subject_type },
        }"
        >{{ feishuSubjectDisplayName(item) }}</RouterLink
      >
      <span v-else-if="column.key === 'subject_type'" class="console-detail-tag">{{
        item.subject_type === 'group' ? '群聊' : '个人'
      }}</span>
      <template v-else>{{ column.value?.(item) ?? '—' }}</template>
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
  <ApprovalForm
    v-if="subject?.subject_type === 'person' && may('applyGrant')"
    v-model:open="applyOpen"
    :initial-subject="subject"
    @saved="notice = '授权申请已登记，等待网关提交飞书。'"
  />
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
