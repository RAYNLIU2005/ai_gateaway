<script setup lang="ts">
import { computed, onScopeDispose, reactive, ref, shallowRef } from 'vue'
import { onBeforeRouteLeave, useRoute } from 'vue-router'
import { Copy, KeyRound } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Alert, AlertDescription } from '@/components/ui/alert'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import RecordLink from '@/components/RecordLink.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { adminApi } from '@/lib/api'
import { appStatuses, type ExecutionToken } from '@/lib/contracts'
import { displayTime } from '@/lib/display'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { limits, parseDays, requiredFields, scopeErrors, type FieldErrors } from '@/lib/validation'

const columns: Column<ExecutionToken>[] = [
  { key: 'name', title: '令牌名称', value: (row) => row.name },
  { key: 'status', title: '状态' },
  {
    key: 'app_status',
    title: '应用查询状态',
    value: (row) => (row.app_status ? appStatuses[row.app_status] : '未登记'),
  },
  { key: 'app_id', title: '应用 ID', mono: true, value: (row) => row.app_id },
  { key: 'expires_at', title: '到期时间', value: (row) => displayTime(row.expires_at) },
  { key: 'created_at', title: '签发时间', value: (row) => displayTime(row.created_at) },
  { key: 'revoked_at', title: '撤销时间', value: (row) => displayTime(row.revoked_at) },
  { key: 'id', title: '令牌 ID', mono: true, value: (row) => row.id },
  { key: 'updated_at', title: '更新时间', value: (row) => displayTime(row.updated_at) },
]
const route = useRoute()
const recordId = computed(() =>
  typeof route.query.record_id === 'string' ? route.query.record_id : undefined,
)
const records = usePage('execution-tokens', { recordId })
const writable = computed(() => may('manageTokens'))
const issueOpen = ref(false)
const revokeOpen = ref(false)
const revoking = shallowRef<ExecutionToken | null>(null)
const form = reactive({ name: '', app_id: '', expires_in_days: '30' })
const errors = ref<FieldErrors>({})
const notice = ref('')
const revealOpen = ref(false)
const raw = ref('')
const tokenText = ref<HTMLElement>()
const copyNotice = ref('')
let fresh = ''

function status(row: ExecutionToken) {
  if (row.revoked_at) return 'revoked'
  return new Date(row.expires_at).valueOf() <= Date.now() ? 'expired' : 'active'
}

function forget() {
  // Remove the visible node's contents immediately, including during pagehide/BFCache.
  if (tokenText.value) tokenText.value.textContent = ''
  raw.value = ''
  fresh = ''
  copyNotice.value = ''
  revealOpen.value = false
}
function hideSensitive() {
  forget()
  issueOpen.value = false
}
// A background tab is still the same open page. Only clean up on actual navigation.
window.addEventListener('pagehide', hideSensitive)
onBeforeRouteLeave(hideSensitive)
onScopeDispose(() => {
  forget()
  window.removeEventListener('pagehide', hideSensitive)
})

function startIssue() {
  forget()
  Object.assign(form, { name: '', app_id: '', expires_in_days: '30' })
  errors.value = {}
  notice.value = ''
  issueOpen.value = true
}
async function issue(signal: AbortSignal) {
  const { name, app_id, expires_in_days } = form
  errors.value = {
    ...requiredFields({ name: [name, '令牌名称', limits.name] }),
    ...scopeErrors({ app_id: [app_id, '应用 ID'] }),
  }
  const days = parseDays(expires_in_days)
  if (days === null) errors.value.expires_in_days = `请输入 1–${limits.days} 之间的整数。`
  if (days === null || Object.keys(errors.value).length) return false
  const result = await session.change(
    (csrf) =>
      adminApi.issueToken(
        {
          name: name.trim(),
          app_id: app_id.trim(),
          expires_in_days: days,
        },
        csrf,
        signal,
      ),
    signal,
    'manageTokens',
  )
  if (!signal.aborted) fresh = result?.token ?? ''
}
function issued() {
  raw.value = fresh
  fresh = ''
  revealOpen.value = !!raw.value
  notice.value = raw.value
    ? '执行令牌已签发。'
    : '签发请求已完成，但没有可显示的令牌。请检查列表，必要时撤销后重新签发。'
  void records.reload()
}
async function copy() {
  if (!raw.value) return
  try {
    await navigator.clipboard.writeText(raw.value)
    if (revealOpen.value)
      copyNotice.value = '已复制。请粘贴到可信的凭证管理工具，并妥善处理剪贴板。'
  } catch {
    if (revealOpen.value) copyNotice.value = '无法访问剪贴板。请选择令牌文本后手动复制。'
  }
}
function startRevoke(row: ExecutionToken) {
  revoking.value = row
  notice.value = ''
  revokeOpen.value = true
}
async function revoke(signal: AbortSignal) {
  const row = revoking.value
  if (!row) return false
  await session.change((csrf) => adminApi.revokeToken(row.id, csrf, signal), signal, 'manageTokens')
}
function revoked() {
  notice.value = '执行令牌已撤销。'
  revoking.value = null
  void records.reload()
}
</script>

<template>
  <PageTitle
    eyebrow="后台配置"
    title="执行令牌"
    description="为可信 Agent 签发或撤销限定应用的执行令牌。轮换时先签发并替换，再撤销旧令牌。"
  >
    <template v-if="writable" #actions
      ><Button @click="startIssue"><KeyRound aria-hidden="true" />签发令牌</Button></template
    >
  </PageTitle>
  <p
    v-if="notice"
    role="status"
    class="rounded-lg border bg-accent px-4 py-3 text-sm text-accent-foreground"
  >
    {{ notice }}
  </p>
  <DataTable
    label="执行令牌"
    empty="尚未签发执行令牌。列表只展示令牌元数据。"
    :source="records"
    :columns="columns"
    :item-key="(row) => row.id"
  >
    <template v-if="recordId" #toolbar>
      <RecordLink :to="{ name: 'execution-tokens', query: {} }" text="显示全部记录" />
    </template>
    <template #cell="{ column, item }"
      ><StatusBadge v-if="column.key === 'status'" :value="status(item)" /><template v-else>{{
        column.value?.(item) ?? '—'
      }}</template></template
    >
    <template v-if="writable" #actions="{ item }"
      ><Button
        v-if="!item.revoked_at"
        size="sm"
        variant="ghost"
        class="text-destructive"
        :aria-label="`撤销令牌 ${item.name}`"
        @click="startRevoke(item)"
        >撤销</Button
      ><span v-else class="pr-3 text-muted-foreground">—</span></template
    >
  </DataTable>
  <template v-if="writable">
    <ActionDialog
      v-model:open="issueOpen"
      title="签发执行令牌"
      description="请先在飞书应用页登记。签发后，令牌明文只会显示一次。"
      submit-label="签发"
      :submit="issue"
      @saved="issued"
    >
      <FieldControl
        v-model="form.name"
        name="token-name"
        label="令牌名称"
        :error="errors.name"
        required
      />
      <FieldControl
        v-model="form.app_id"
        name="token-app"
        label="应用 ID"
        :error="errors.app_id"
        required
      />
      <FieldControl
        v-model="form.expires_in_days"
        name="token-days"
        label="有效期（天）"
        type="number"
        :hint="`可设为 1–${limits.days} 天。`"
        :error="errors.expires_in_days"
        required
      />
    </ActionDialog>
    <ActionDialog
      v-model:open="revokeOpen"
      title="撤销执行令牌"
      :description="`撤销 ${revoking?.name ?? '该令牌'} 后，Agent 将无法再使用此令牌发起新的执行。历史记录会保留。`"
      submit-label="确认撤销"
      destructive
      :submit="revoke"
      @saved="revoked"
    />
    <Dialog
      :open="revealOpen"
      @update:open="
        (value) => {
          if (!value) forget()
        }
      "
    >
      <DialogContent class="sm:max-w-lg">
        <DialogHeader
          ><DialogTitle>保存令牌明文</DialogTitle
          ><DialogDescription
            >切换浏览器标签页不会关闭此弹窗。关闭弹窗、刷新或离开此页面后，将无法再次查看此令牌。</DialogDescription
          ></DialogHeader
        >
        <Alert
          ><AlertDescription
            >仅向受信任的 Agent 交付。不要将令牌放入聊天、模型上下文或运行日志。</AlertDescription
          ></Alert
        >
        <code
          v-if="raw"
          ref="tokenText"
          class="select-all whitespace-pre-wrap break-all rounded-lg border bg-muted p-3 text-sm"
          data-testid="issued-token"
          >{{ raw }}</code
        >
        <p v-if="copyNotice" role="status" class="text-sm text-muted-foreground">
          {{ copyNotice }}
        </p>
        <DialogFooter>
          <Button variant="outline" @click="copy"><Copy aria-hidden="true" />复制令牌</Button>
          <Button @click="forget">完成并清除</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </template>
</template>
