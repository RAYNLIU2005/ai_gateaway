<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import DetailState from '@/components/DetailState.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import {
  buildSqlExecutionExample,
  readSqlExecutionContext,
  validateSqlTestInput,
  type SqlTestInput,
} from '@/lib/sql-test'
import { useRecordDetail } from '@/lib/use-record-detail'
import { requestIdPattern, type FieldErrors } from '@/lib/validation'

const sql = ref('')
const parameters = ref('')
const errors = ref<FieldErrors>({})
const exampleSql = 'SELECT id FROM example.orders WHERE id >= $1 LIMIT 10'
const draft = ref<SqlTestInput | null>(null)
const draftText = computed(() => (draft.value ? JSON.stringify(draft.value, null, 2) : ''))
const executionExample = computed(() =>
  JSON.stringify(
    buildSqlExecutionExample(draft.value ?? { sql: exampleSql, parameters: [1] }),
    null,
    2,
  ),
)
const copyMessage = ref('')
const requestId = ref('')
const requestError = ref('')
const record = useRecordDetail('sql-requests')
const { item, loading, fault } = record
const auditedContext = computed(() =>
  item.value ? JSON.stringify(readSqlExecutionContext(item.value), null, 2) : '',
)

watch([sql, parameters], () => {
  draft.value = null
  copyMessage.value = ''
  errors.value = {}
})
watch(requestId, () => {
  requestError.value = ''
  record.close()
})

function prepare() {
  const verified = validateSqlTestInput(sql.value, parameters.value)
  errors.value = verified.errors
  copyMessage.value = ''
  draft.value = verified.input
}

async function copyDraft() {
  const value = draftText.value
  if (!value) return
  try {
    await navigator.clipboard.writeText(value)
    if (draftText.value === value) copyMessage.value = '已复制请求草稿。'
  } catch {
    if (draftText.value === value) copyMessage.value = '无法访问剪贴板，请手动复制下方内容。'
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
    eyebrow="运行与审计"
    title="SQL 运行验证"
    description="通过已接入的 Agent 调用现有 SQL 执行接口，再用请求 ID 核对真实运行结果。后台不会代替 Agent 提交请求。"
  />
  <Card>
    <CardHeader><CardTitle>1. 准备测试请求</CardTitle></CardHeader>
    <CardContent class="space-y-4">
      <form novalidate class="space-y-4" @submit.prevent="prepare">
        <FieldControl
          v-model="sql"
          name="test-sql"
          label="SQL"
          multiline
          required
          :placeholder="exampleSql"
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
          <Button type="submit">生成请求草稿</Button>
          <Button v-if="draft" type="button" variant="outline" @click="copyDraft">复制草稿</Button>
          <p v-if="copyMessage" role="status" class="text-sm text-muted-foreground">
            {{ copyMessage }}
          </p>
        </div>
      </form>
      <div v-if="draft" class="space-y-2">
        <p class="text-sm font-medium">请求草稿 · 尚未执行</p>
        <pre class="max-h-56 overflow-auto rounded-md border bg-muted p-3 text-sm">{{
          draftText
        }}</pre>
        <p class="text-sm text-muted-foreground">
          在已授权的飞书群或私聊中，让接入的 Agent 使用这组 SQL 和参数调用
          <code class="break-all">POST /api/sql-executions</code>。 Agent
          从真实会话获取飞书上下文，并使用已配置的数据源和令牌，不要将令牌粘贴到聊天或后台。
        </p>
      </div>
      <section class="space-y-2 border-t pt-4" aria-labelledby="sql-execution-example">
        <h3 id="sql-execution-example" class="text-sm font-medium">完整接口请求示例</h3>
        <p class="text-sm text-muted-foreground">
          仅用于核对请求结构。<code>data_source_id</code> 取自 Agent 的配置；<code
            >feishu_context</code
          >
          六项必填，由 Agent 从真实飞书事件获取，不使用下方示例值。群聊为 <code>group</code>，按
          <code>chat_id</code> 检查授权；私聊为 <code>p2p</code>，按 <code>sender_open_id</code>
          检查授权。
        </p>
        <pre class="max-h-80 overflow-auto rounded-md border bg-muted p-3 text-sm">{{
          executionExample
        }}</pre>
      </section>
    </CardContent>
  </Card>
  <Card>
    <CardHeader><CardTitle>2. 核对实际运行记录</CardTitle></CardHeader>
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
        <p class="text-muted-foreground">以下来自该请求的审计记录；未记录的值显示为 null。</p>
        <pre class="max-h-72 overflow-auto rounded-md border bg-muted p-3">{{
          auditedContext
        }}</pre>
        <Button variant="outline" size="sm" as-child>
          <RouterLink :to="{ name: 'audit-events', query: { request_id: item.request_id } }">
            查看关联审计
          </RouterLink>
        </Button>
      </div>
    </CardContent>
  </Card>
</template>
