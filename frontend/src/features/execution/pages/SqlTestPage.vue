<script setup lang="ts">
import { useRoute } from 'vue-router'
const requestedApp = useRoute()?.query?.app_id

import { computed, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue'
import DetailState from '@/components/DetailState.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { show } from '@/lib/display'
import { adminApi } from '@/lib/api'
import type { GatewayApp } from '@/lib/contracts'
import { session } from '@/lib/session'
import {
  executeSqlTest,
  SqlExecutionError,
  type SqlExecutionResult,
} from '@/features/execution/sql-execution'
import {
  readSqlExecutionContext,
  sqlExecutionIdentifiers,
  validateSqlExecutionDraft,
  validateSqlTestInput,
  type SqlExecutionDraftFields,
} from '@/features/execution/sql-test'
import { useRecordDetail } from '@/lib/use-record-detail'
import { usePage } from '@/lib/use-page'
import { requestIdPattern, type FieldErrors } from '@/lib/validation'

const sql = ref('')
const parameters = ref('')
const errors = ref<FieldErrors>({})
const apps = usePage('gateway-apps', { limit: 100 })
const appOptions = computed<GatewayApp[]>(() =>
  (apps.page.value?.items ?? []).filter(
    (app) => app.status === 'enabled' && app.enabled_capabilities.includes('query_sql'),
  ),
)
const appsLoading = computed(() => apps.loading.value)
const sqlContextIdentifiers = sqlExecutionIdentifiers.filter(([key]) => key !== 'app_id')
const context = reactive<SqlExecutionDraftFields>({
  chat_type: '',
  chat_id: '',
  sender_open_id: '',
  app_id: typeof requestedApp === 'string' ? requestedApp : '',
  message_id: '',
})
type DraftMode = 'full' | 'sql'
const draft = ref<{ mode: DraftMode; json: string } | null>(null)
const copyMessage = ref('')
const token = ref('')
const running = ref(false)
const result = shallowRef<SqlExecutionResult | null>(null)
const executionFault = shallowRef<SqlExecutionError | null>(null)
let controller: AbortController | null = null

const requestId = ref('')
const requestError = ref('')
const record = useRecordDetail('sql-requests')
const { item, loading, fault } = record
const auditedContext = computed(() =>
  item.value ? JSON.stringify(readSqlExecutionContext(item.value), null, 2) : '',
)

watch([sql, parameters, context], () => {
  result.value = null
  executionFault.value = null
  draft.value = null
  copyMessage.value = ''
  errors.value = {}
})
watch(
  () => context.app_id,
  () => {
    clearToken()
  },
)
watch(requestId, () => {
  requestError.value = ''
  record.close()
})

function clearToken() {
  token.value = ''
  const input = document.getElementById('sql-execution-token')
  if (input instanceof HTMLInputElement) input.value = ''
}

function clearExecution() {
  clearToken()
  controller?.abort()
  controller = null
  running.value = false
  result.value = null
  executionFault.value = null
}

function onVisibilityChange() {
  if (document.visibilityState === 'hidden') clearToken()
}

watch(session.identity, clearExecution, { flush: 'sync' })
window.addEventListener('pagehide', clearExecution)
document.addEventListener('visibilitychange', onVisibilityChange)
onScopeDispose(() => {
  clearExecution()
  window.removeEventListener('pagehide', clearExecution)
  document.removeEventListener('visibilitychange', onVisibilityChange)
})

function prepare(mode: DraftMode) {
  const verified =
    mode === 'full'
      ? validateSqlExecutionDraft(sql.value, parameters.value, context)
      : validateSqlTestInput(sql.value, parameters.value)
  errors.value = verified.errors
  copyMessage.value = ''
  draft.value = verified.input ? { mode, json: JSON.stringify(verified.input, null, 2) } : null
}

async function copyDraft() {
  const value = draft.value
  if (!value) return
  try {
    await navigator.clipboard.writeText(value.json)
    if (draft.value === value) copyMessage.value = '已复制请求草稿。'
  } catch {
    if (draft.value === value) copyMessage.value = '无法访问剪贴板，请手动复制下方内容。'
  }
}

async function run() {
  if (running.value) return
  const verified = validateSqlExecutionDraft(sql.value, parameters.value, context)
  errors.value = verified.errors
  if (!verified.input) return

  const pending = new AbortController()
  controller = pending
  running.value = true
  result.value = null
  executionFault.value = null
  try {
    if (!token.value) {
      const issued = await session.change(
        (csrf) =>
          adminApi.issueToken(
            verified.input!.feishu_context.app_id,
            { name: 'SQL 运行验证', expires_in_days: 1 },
            csrf,
            pending.signal,
          ),
        pending.signal,
        'manageTokens',
      )
      token.value = issued.token
    }
    const data = await executeSqlTest(verified.input, token.value, pending.signal)
    if (controller !== pending) return
    result.value = data
    requestId.value = data.request_id
  } catch (error) {
    if (controller !== pending) return
    executionFault.value =
      error instanceof SqlExecutionError
        ? error
        : new SqlExecutionError('EXECUTION_ERROR', '无法确认执行结果，请先核对运行记录。')
    if (executionFault.value.requestId) requestId.value = executionFault.value.requestId
  } finally {
    if (controller === pending) {
      controller = null
      running.value = false
    }
  }
}

function lookUp() {
  const id = requestId.value.trim().toLowerCase()
  if (!requestIdPattern.test(id)) {
    requestError.value = '请输入完整的 32 位十六进制请求 ID。'
    return
  }
  if (record.isOpen.value) void record.reload()
  else record.open(id)
}
</script>

<template>
  <PageTitle
    eyebrow="应用接入"
    title="SQL 联调验证"
    description="选择已登记的网关 App，使用 Agent 已核验的飞书上下文通过原有只读接口真实查询，再按请求 ID 核对运行记录。"
  />
  <Card>
    <CardHeader><CardTitle>准备并执行测试请求</CardTitle></CardHeader>
    <CardContent class="space-y-4">
      <form novalidate @submit.prevent="prepare('full')">
        <fieldset :disabled="running" class="grid min-w-0 items-start gap-4 xl:grid-cols-2">
          <fieldset class="min-w-0 space-y-3 rounded-lg border p-4">
            <legend class="px-2 text-sm font-medium">1 · 选择调用上下文</legend>
            <p class="text-sm text-muted-foreground">
              生成完整报文或运行时必填。请从 Agent
              已核验的飞书事件取得上下文。后台不会校验飞书身份，也不会对接飞书。
            </p>
            <div class="grid gap-4 sm:grid-cols-2">
              <FieldControl
                name="sql-context-chat_type"
                label="会话类型（chat_type）"
                :error="errors.chat_type"
                required
              >
                <template #default="{ id, invalid, describedBy }">
                  <select
                    :id="id"
                    v-model="context.chat_type"
                    class="field-select"
                    :aria-invalid="invalid"
                    :aria-describedby="describedBy"
                    required
                  >
                    <option value="" disabled>请选择会话类型</option>
                    <option value="group">群聊（group）</option>
                    <option value="p2p">私聊（p2p）</option>
                  </select>
                </template>
              </FieldControl>
              <FieldControl
                v-for="[key, label] in sqlContextIdentifiers"
                :key="key"
                v-model="context[key]"
                :name="`sql-context-${key}`"
                :label="`${label}（${key}）`"
                :error="errors[key]"
                autocomplete="off"
                required
              />
              <FieldControl
                name="sql-context-app_id"
                label="网关应用（app_id）"
                :error="errors.app_id"
                required
                hint="令牌由后台按所选应用自动签发，仅在本页面内存中使用。"
              >
                <template #default="{ id, invalid, describedBy }">
                  <select
                    :id="id"
                    v-model="context.app_id"
                    class="field-select"
                    :aria-invalid="invalid"
                    :aria-describedby="describedBy"
                    :disabled="appsLoading || running"
                    required
                  >
                    <option value="" disabled>
                      {{ appsLoading ? '正在加载应用…' : '请选择网关应用' }}
                    </option>
                    <option v-for="app in appOptions" :key="app.app_id" :value="app.app_id">
                      {{ app.display_name }}（{{ app.app_id }}）
                    </option>
                  </select>
                </template>
              </FieldControl>
            </div>
          </fieldset>
          <div class="min-w-0 space-y-4 rounded-lg border p-4">
            <h3 class="text-sm font-semibold">2 · 填写 SQL 并验证</h3>
            <FieldControl
              v-model="sql"
              name="test-sql"
              label="SQL"
              multiline
              required
              placeholder="SELECT id FROM example.orders WHERE id >= $1 LIMIT 10"
              :error="errors.sql"
              hint="用已有授权的 schema.表名或视图名替换示例。实际只读规则和权限由执行接口校验。"
            />
            <FieldControl
              v-model="parameters"
              name="test-parameters"
              label="参数（JSON）"
              multiline
              placeholder="[1]"
              :error="errors.parameters"
              hint="顺序对应 $1、$2 等占位符；没有参数时可留空。"
            />
            <div class="flex flex-wrap items-center gap-2">
              <Button type="submit">生成完整联调请求</Button>
              <Button type="button" variant="secondary" @click="prepare('sql')"
                >仅生成 SQL 草稿</Button
              >
              <Button v-if="draft" type="button" variant="outline" @click="copyDraft"
                >复制草稿</Button
              >
              <p v-if="copyMessage" role="status" class="text-sm text-muted-foreground">
                {{ copyMessage }}
              </p>
            </div>
            <section class="space-y-3 border-t pt-4" aria-labelledby="sql-execution-title">
              <h3 id="sql-execution-title" class="text-sm font-medium">实际执行</h3>
              <p class="text-sm text-muted-foreground">
                执行令牌由后台按所选 App 自动获取，页面不会要求输入令牌。
              </p>
              <Button type="button" :disabled="running" @click="run">
                {{ running ? '正在执行…' : '实际执行 SQL' }}
              </Button>
            </section>
          </div>
        </fieldset>
      </form>
      <div v-if="draft" class="min-w-0 space-y-2">
        <p class="text-sm font-medium">
          {{ draft.mode === 'full' ? '完整联调请求' : 'SQL 草稿' }} · 预览
        </p>
        <pre class="max-h-80 overflow-auto rounded-md border bg-muted p-3 text-sm">{{
          draft.json
        }}</pre>
        <p v-if="draft.mode === 'full'" class="text-sm text-muted-foreground">
          这是 <code>POST /api/sql-executions</code> 的报文预览，不含令牌。群聊按会话 ID
          授权，私聊按发起用户 Open ID 授权。
        </p>
        <p v-else class="text-sm text-muted-foreground">
          在已授权的飞书会话中交给 Agent 使用这组 SQL 和参数。Agent
          从真实会话获取身份，不要将执行令牌粘贴到聊天或后台。
        </p>
      </div>
      <Alert v-if="executionFault" variant="destructive" role="alert" class="break-all">
        <AlertTitle>SQL 执行未成功</AlertTitle>
        <AlertDescription>
          <p>{{ executionFault.message }}</p>
          <p v-if="executionFault.status === 503">
            HTTP 状态：503<template v-if="executionFault.detail">
              · 服务端详情：{{ executionFault.detail }}</template
            >
          </p>
          <p>
            错误码：{{ executionFault.code
            }}<template v-if="executionFault.requestId">
              · 请求 ID：{{ executionFault.requestId }}</template
            >
          </p>
        </AlertDescription>
      </Alert>
      <section
        v-if="result"
        class="min-w-0 space-y-3 border-t pt-4"
        aria-labelledby="sql-result-title"
      >
        <h3 id="sql-result-title" class="text-sm font-medium">SQL 执行结果</h3>
        <p class="break-all text-sm" role="status">
          请求 ID：{{ result.request_id }} · 返回 {{ result.row_count }} 行
          <span v-if="result.truncated"> · 结果已截断</span>
        </p>
        <div v-if="result.columns.length" class="max-h-96 overflow-auto rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead v-for="(column, index) in result.columns" :key="index">{{
                  column
                }}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="(row, index) in result.rows" :key="index">
                <TableCell
                  v-for="(cell, columnIndex) in row"
                  :key="columnIndex"
                  class="max-w-80 whitespace-pre-wrap break-all"
                  >{{ cell === null ? 'NULL' : show(cell) }}</TableCell
                >
              </TableRow>
            </TableBody>
          </Table>
        </div>
        <p v-if="!result.rows.length" class="text-sm text-muted-foreground">没有返回数据行。</p>
      </section>
    </CardContent>
  </Card>
  <Card>
    <CardHeader><CardTitle>3 · 核对实际运行记录</CardTitle></CardHeader>
    <CardContent class="space-y-4">
      <form novalidate class="flex flex-wrap items-start gap-2" @submit.prevent="lookUp">
        <div class="min-w-48 max-w-sm flex-1">
          <FieldControl
            v-model="requestId"
            name="test-request-id"
            label="请求 ID"
            autocomplete="off"
            :error="requestError"
            hint="使用执行接口响应中的请求 ID（错误响应为 error.request_id）。"
          />
        </div>
        <Button type="submit" class="mt-6" :disabled="loading">查询运行记录</Button>
      </form>
      <DetailState :loading="loading" :error="fault" @retry="record.reload()" />
      <div v-if="item" class="space-y-3 border-t pt-4 text-sm" role="status">
        <div class="flex flex-wrap items-center gap-x-4 gap-y-2">
          <StatusBadge :value="item.status" />
          <span>返回行数：{{ item.row_count ?? '—' }}</span>
          <span>耗时：{{ item.elapsed_ms === null ? '—' : `${item.elapsed_ms} 毫秒` }}</span>
          <span v-if="item.error_code" class="break-all font-mono">{{ item.error_code }}</span>
        </div>
        <p class="break-all text-muted-foreground">请求 ID：{{ item.request_id }}</p>
        <h3 class="font-medium">实际数据源与飞书参数</h3>
        <p class="text-muted-foreground">以下来自该请求的运行记录；未记录的值显示为 null。</p>
        <pre class="max-h-72 overflow-auto rounded-md border bg-muted p-3">{{
          auditedContext
        }}</pre>
      </div>
    </CardContent>
  </Card>
</template>
