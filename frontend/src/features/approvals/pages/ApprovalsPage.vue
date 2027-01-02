<script setup lang="ts">
import { computed, reactive, ref, shallowRef, watch } from 'vue'
import { Plus } from '@lucide/vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { Button } from '@/components/ui/button'
import ActionDialog from '@/components/ActionDialog.vue'
import ApprovalForm from '@/features/approvals/components/ApprovalForm.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import DetailState from '@/components/DetailState.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { adminApi } from '@/lib/api'
import type {
  Approval,
  ApprovalSummary,
  Decision,
  Identifier,
  RegexApprovalSummary,
} from '@/lib/contracts'
import {
  approvalOperatorName,
  approvalSourceLabel,
  displayTime,
  oaStatusLabel,
  statusLabel,
  subjectLabels,
  subjectName,
} from '@/lib/display'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { useRecordDetail } from '@/lib/use-record-detail'
import { limits, objectLabel, requiredFields, type FieldErrors } from '@/lib/validation'

const route = useRoute()
const approvalViews = {
  all: '全部申请',
  pending: '待处理',
  synced: '已同步',
  rejected: '已拒绝',
  sync_error: '同步异常',
} as const
const approvalView = ref<keyof typeof approvalViews>('all')
watch(
  () => route.query.pending,
  (value) => {
    approvalView.value = value === '1' ? 'pending' : 'all'
  },
  { immediate: true },
)
const selectedSubject = computed(() =>
  typeof route.query.subject_id === 'string' ? route.query.subject_id : '',
)
const subjectScope = {
  subjectSearch: selectedSubject,
  subjectType: (): 'person' | 'group' | undefined =>
    route.query.subject_type === 'person'
      ? 'person'
      : route.query.subject_type === 'group'
        ? 'group'
        : undefined,
  approvalView,
}
const mode = ref<'objects' | 'regex'>('objects')
const records = usePage('approvals', {
  ...subjectScope,
  enabled: computed(() => mode.value === 'objects'),
})
const regexRecords = usePage('regex-approvals', {
  ...subjectScope,
  enabled: computed(() => mode.value === 'regex'),
})
const regexRecord = useRecordDetail('regex-approvals')
const regexOAStatus = (row: RegexApprovalSummary) =>
  oaStatusLabel(row.status === 'pending' && !row.oa_instance_code ? 'queued' : row.status)
const regexSource = (row: RegexApprovalSummary) => (row.requested_by ? '管理后台' : 'Agent')
const regexOperationLabel = (row: Pick<RegexApprovalSummary, 'operation'>) =>
  row.operation === 'restore' ? '历史排除恢复' : '正则授权'
const regexColumns: Column<RegexApprovalSummary>[] = [
  { key: 'id', title: '审批 ID', mono: true, value: (row) => row.id },
  { key: 'status', title: '飞书状态', value: regexOAStatus },
  { key: 'source', title: '来源', value: regexSource },
  { key: 'requested_by', title: '后台操作者', value: approvalOperatorName },
  {
    key: 'subject',
    title: '主体',
    value: (row) => `${subjectLabels[row.subject_type]} · ${subjectName(row)}`,
  },
  { key: 'schema', title: 'Schema', mono: true, value: (row) => row.schema },
  { key: 'pattern', title: '对象名正则', mono: true, value: (row) => row.pattern },
  { key: 'created_at', title: '申请时间', value: (row) => displayTime(row.created_at) },
]
const regexFields = computed(() => {
  const row = regexRecord.item.value
  return row
    ? [
        { label: '审批 ID', value: row.id },
        { label: '规则 ID', value: row.rule_id },
        { label: '来源', value: regexSource(row) },
        { label: '飞书状态', value: regexOAStatus(row) },
        { label: '主体', value: `${subjectLabels[row.subject_type]} · ${subjectName(row)}` },
        { label: '主体 ID', value: row.subject_id },
        { label: '应用 ID', value: row.app_id },
        { label: 'Schema', value: row.schema },
        { label: '对象名正则', value: row.pattern },
        { label: '操作', value: regexOperationLabel(row) },
        { label: '申请范围', value: '当前及未来匹配的对象' },
        { label: '申请理由', value: row.reason },
        { label: '后台操作者', value: approvalOperatorName(row) },
        { label: '飞书发起人', value: row.oa_applicant_open_id },
        { label: '飞书实例 ID', value: row.oa_instance_code },
        { label: '同步错误码', value: row.oa_error },
        { label: '申请时间', value: displayTime(row.created_at) },
        { label: '审批时间', value: displayTime(row.decided_at) },
      ]
    : []
})

const router = useRouter()
const canApply = computed(() => may('applyGrant'))
const canDecide = computed(() => may('decideApproval'))
const isOwnRequest = (row: Approval) =>
  String(row.requested_by) === String(session.identity.value?.id)
const applyOpen = ref(false)
const decisionOpen = ref(false)
const record = useRecordDetail('approvals')
const { item: selected, isOpen, loading, fault } = record
const target = shallowRef<Identifier | null>(null)
const form = reactive({ decision: 'approved' as Decision, reason: '' })
const errors = ref<FieldErrors>({})
const notice = ref('')
const linkedId = computed(() =>
  typeof route.query.approval_id === 'string' && route.name === 'approvals'
    ? route.query.approval_id
    : '',
)
const columns: Column<ApprovalSummary>[] = [
  { key: 'id', title: '审批 ID', mono: true, value: (row) => row.id },
  { key: 'status', title: '网关状态' },
  {
    key: 'source',
    title: '来源',
    value: approvalSourceLabel,
  },
  { key: 'oa_status', title: '飞书状态', value: (row) => oaStatusLabel(row.oa_status) },
  { key: 'subject_type', title: '主体类型', value: (row) => subjectLabels[row.subject_type] },
  { key: 'subject_name', title: '主体名称', value: subjectName },
  { key: 'requested_by', title: '后台操作者', value: approvalOperatorName },
  { key: 'decided_at', title: '审批时间', value: (row) => displayTime(row.decided_at) },
  { key: 'created_at', title: '申请时间', value: (row) => displayTime(row.created_at) },
  { key: 'updated_at', title: '更新时间', value: (row) => displayTime(row.updated_at) },
]
const fields = computed(() => {
  const row = selected.value
  return row
    ? [
        { label: '审批 ID', value: row.id },
        { label: '网关状态', value: statusLabel(row.status) },
        { label: '来源', value: approvalSourceLabel(row) },
        ...(row.oa_status
          ? [
              { label: '飞书状态', value: oaStatusLabel(row.oa_status) },
              { label: '飞书实例 ID', value: row.oa_instance_code },
              ...(row.oa_error ? [{ label: '同步错误码', value: row.oa_error }] : []),
            ]
          : []),
        { label: '主体类型', value: subjectLabels[row.subject_type] },
        { label: '主体名称', value: subjectName(row) },
        { label: '应用 ID', value: row.app_id },
        { label: '主体 ID', value: row.subject_id },
        { label: '拟授予对象', value: row.objects.map(objectLabel).join('\n') },
        { label: '申请理由', value: row.reason },
        { label: '后台操作者', value: approvalOperatorName(row) },
        ...(row.oa_status ? [{ label: '飞书发起人', value: row.oa_applicant_open_id }] : []),
        { label: '申请时间', value: displayTime(row.created_at) },
        { label: '审批人', value: row.oa_status ? '飞书 OA' : row.decided_by },
        { label: '决定理由', value: row.decision_reason },
        { label: '审批时间', value: displayTime(row.decided_at) },
        { label: '更新时间', value: displayTime(row.updated_at) },
      ]
    : []
})

watch(
  linkedId,
  (id) => {
    if (id) {
      mode.value = 'objects'
      record.open(id)
    } else record.close()
  },
  { immediate: true },
)
watch(
  () => route.query.regex_approval_id,
  (id) => {
    if (typeof id === 'string' && id) {
      mode.value = 'regex'
      regexRecord.open(id)
    } else regexRecord.close()
  },
  { immediate: true },
)
function closeRegexDetails() {
  regexRecord.close()
  if (route.query.regex_approval_id)
    void router.replace({ query: { ...route.query, regex_approval_id: undefined } })
}
watch(
  () => route.query.apply,
  (apply) => {
    if (apply === '1' && route.name === 'approvals' && canApply.value) startApply()
  },
  { immediate: true },
)

function closeDetails() {
  record.close()
  if (linkedId.value) void router.replace({ query: { ...route.query, approval_id: undefined } })
}
function startApply() {
  notice.value = ''
  applyOpen.value = true
}
function setApplyOpen(value: boolean) {
  applyOpen.value = value
  if (!value && route.query.apply)
    void router.replace({ query: { ...route.query, apply: undefined } })
}
function applied(type: 'objects' | 'regex') {
  notice.value = '授权申请已登记，等待网关提交飞书。'
  if (mode.value === type) void (type === 'regex' ? regexRecords : records).reload()
  else mode.value = type
}
function startDecision(row: Approval) {
  if (row.oa_status) return
  closeDetails()
  notice.value = ''
  target.value = row.id
  Object.assign(form, { decision: 'approved', reason: '' })
  errors.value = {}
  decisionOpen.value = true
}
async function decide(signal: AbortSignal) {
  const id = target.value
  errors.value = requiredFields({ reason: [form.reason, '决定理由', limits.reason] })
  if (!['approved', 'rejected'].includes(form.decision))
    errors.value.decision = '请选择批准或拒绝。'
  if (id === null || Object.keys(errors.value).length) return false
  const body = { decision: form.decision, reason: form.reason.trim() }
  await session.change((csrf) => adminApi.decide(id, body, csrf, signal), signal, 'decideApproval')
}
function decided() {
  notice.value =
    form.decision === 'approved'
      ? '审批已批准。可在权限记录中查看生效授权。'
      : '审批已拒绝，未生成对象授权。'
  target.value = null
  void records.reload()
}
</script>

<template>
  <PageTitle
    eyebrow="访问管理"
    title="审批中心"
    description="飞书处理 OA 审批，网关同步结果并写入授权。"
  >
    <template v-if="canApply" #actions
      ><Button @click="startApply"><Plus aria-hidden="true" />发起个人申请</Button></template
    >
  </PageTitle>
  <nav class="console-tabs" aria-label="审批状态">
    <Button
      v-for="(label, key) in approvalViews"
      :key="key"
      :variant="approvalView === key ? 'default' : 'ghost'"
      :aria-pressed="approvalView === key"
      @click="approvalView = key"
      >{{ label }}</Button
    >
    <RouterLink v-if="selectedSubject" class="console-link" :to="{ name: 'approvals' }"
      >清除主体筛选 ×</RouterLink
    >
  </nav>
  <p
    v-if="notice"
    role="status"
    class="rounded-lg border bg-accent px-4 py-3 text-sm text-accent-foreground"
  >
    {{ notice }}
  </p>
  <div class="flex gap-2" role="group" aria-label="申请类型筛选">
    <Button
      :variant="mode === 'objects' ? 'default' : 'outline'"
      :aria-pressed="mode === 'objects'"
      @click="mode = 'objects'"
      >按对象</Button
    >
    <Button
      :variant="mode === 'regex' ? 'default' : 'outline'"
      :aria-pressed="mode === 'regex'"
      @click="mode = 'regex'"
      >按正则</Button
    >
  </div>
  <DataTable
    v-if="mode === 'regex'"
    label="正则授权审批"
    empty="尚无正则授权申请。"
    :source="regexRecords"
    :columns="regexColumns"
    :item-key="(row) => row.id"
  >
    <template #actions="{ item }">
      <Button
        size="sm"
        variant="ghost"
        :aria-label="`查看正则审批 ${item.id} 的详情`"
        @click="regexRecord.open(item.id)"
        >查看详情</Button
      >
    </template>
  </DataTable>
  <DataTable
    v-else
    label="对象授权审批"
    empty="尚无对象授权申请。提交后可在此追踪审批状态。"
    :source="records"
    :columns="columns"
    :item-key="(row) => row.id"
  >
    <template #cell="{ column, item }"
      ><StatusBadge v-if="column.key === 'status'" :value="item.status" /><template v-else>{{
        column.value?.(item) ?? '—'
      }}</template></template
    >
    <template #actions="{ item }"
      ><Button
        size="sm"
        variant="ghost"
        :aria-label="`查看审批 ${item.id} 的详情`"
        @click="record.open(item.id)"
        >查看详情</Button
      ></template
    >
  </DataTable>
  <RecordSheet
    :open="isOpen"
    title="对象授权审批详情"
    description="核对授权主体、对象快照和申请理由，并查看审批决定。"
    :fields="fields"
    @update:open="
      (value) => {
        if (!value) closeDetails()
      }
    "
  >
    <DetailState :loading="loading" :error="fault" @retry="record.reload()" />
    <template #actions>
      <section v-if="selected" class="mb-3 space-y-3 rounded-xl bg-muted p-4 text-sm">
        <strong>审批进度</strong>
        <ol class="space-y-2 border-l-2 border-primary pl-3">
          <li>申请已创建 · {{ displayTime(selected.created_at) }}</li>
          <li v-if="selected.oa_status">飞书 OA · {{ selected.oa_status }}</li>
          <li>网关 · {{ statusLabel(selected.status) }}</li>
        </ol>
        <RouterLink
          class="console-link"
          :to="{
            name: 'feishu-subjects',
            query: { record_id: selected.subject_id, subject_type: selected.subject_type },
          }"
          >查看当前权限 →</RouterLink
        >
      </section>
      <p v-if="selected?.oa_status" class="text-sm text-muted-foreground">
        此申请由飞书处理，后台定期同步结果，不能在这里手工审批。
      </p>
      <Button
        v-else-if="selected?.status === 'pending' && canDecide && !isOwnRequest(selected)"
        @click="startDecision(selected)"
        >作出审批决定</Button
      >
      <p
        v-else-if="selected?.status === 'pending' && canDecide && isOwnRequest(selected)"
        class="text-sm text-muted-foreground"
      >
        申请人不能审批自己的申请，请由其他具备审批权限的管理员处理。
      </p></template
    >
  </RecordSheet>
  <RecordSheet
    :open="regexRecord.isOpen.value"
    title="正则授权审批详情"
    description="此申请由飞书审批，后台不会手工批准。"
    :fields="regexFields"
    @update:open="
      (value) => {
        if (!value) closeRegexDetails()
      }
    "
  >
    <DetailState
      :loading="regexRecord.loading.value"
      :error="regexRecord.fault.value"
      @retry="regexRecord.reload()"
    />
  </RecordSheet>
  <ApprovalForm
    v-if="canApply"
    :open="applyOpen"
    :initial-mode="mode"
    @update:open="setApplyOpen"
    @saved="applied"
  />
  <ActionDialog
    v-if="canDecide"
    v-model:open="decisionOpen"
    title="作出审批决定"
    :description="`审批 ID：${target ?? '—'}。提交后不可更改决定。`"
    submit-label="提交决定"
    :destructive="form.decision === 'rejected'"
    :submit="decide"
    @saved="decided"
  >
    <FieldControl name="decision-choice" label="审批决定" :error="errors.decision" required>
      <template #default="{ id, invalid, describedBy }"
        ><select
          :id="id"
          v-model="form.decision"
          class="field-select"
          :aria-invalid="invalid"
          :aria-describedby="describedBy"
        >
          <option value="approved">批准并生成授权</option>
          <option value="rejected">拒绝申请</option>
        </select></template
      >
    </FieldControl>
    <FieldControl
      v-model="form.reason"
      name="decision-reason"
      label="决定理由"
      :error="errors.reason"
      :hint="`最多 ${limits.reason} 字。`"
      multiline
      required
    />
  </ActionDialog>
</template>
