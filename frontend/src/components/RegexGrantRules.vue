<script setup lang="ts">
import { computed, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue'
import ActionDialog from '@/components/ActionDialog.vue'
import ErrorNotice from '@/components/ErrorNotice.vue'
import FieldControl from '@/components/FieldControl.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import RegexGrantPagination from '@/components/RegexGrantPagination.vue'
import RegexGrantTable from '@/components/RegexGrantTable.vue'
import { Button } from '@/components/ui/button'
import { adminApi } from '@/lib/api'
import type {
  FeishuSubject,
  Page,
  RegexGrantDraft,
  RegexGrantOptions,
  RegexGrantPreview,
  RegexGrantRequest,
  RegexGrantRule,
} from '@/lib/contracts'
import { displayTime, kindLabel, oaStatusLabel, subjectLabels } from '@/lib/display'
import { may, session } from '@/lib/session'

const props = defineProps<{ subject: FeishuSubject }>()
const open = defineModel<boolean>('open', { required: true })
const owner = computed(() => may('manageRegexGrants'))
const rules = shallowRef<Page<RegexGrantRule> | null>(null)
const options = shallowRef<RegexGrantOptions | null>(null)
const preview = shallowRef<Page<RegexGrantPreview> | null>(null)
const history = shallowRef<Page<RegexGrantRequest> | null>(null)
const editor = shallowRef<RegexGrantRule | 'new' | null>(null)
const details = shallowRef<RegexGrantRule | null>(null)
const draft = reactive<RegexGrantDraft>({ schema: '', pattern: '' })
const busy = ref(false)
const notice = ref('')
const error = shallowRef<unknown>(null)
let pending: AbortController | undefined

type Action = { kind: 'disable'; rule: RegexGrantRule }
const action = shallowRef<Action | null>(null)
const actionOpen = ref(false)
const actions = {
  disable: {
    title: '停用规则',
    description: '立即撤掉此规则的授权来源并取消待批变更。其他规则和人工来源不受影响。',
  },
}
const previewLabels = { effective: '已授权', will_grant: '同步后新增' }
const appOptions = computed(() => options.value?.apps ?? [])
const hasToken = (rule: RegexGrantRule) =>
  rule.app_id ? appOptions.value.includes(rule.app_id) : appOptions.value.length > 0
const schemaOptions = computed(() => options.value?.schemas ?? [])
const ready = computed(() => Boolean(draft.schema && draft.pattern))

function reset() {
  pending?.abort()
  pending = undefined
  busy.value = false
  error.value = null
  notice.value = ''
  rules.value = null
  options.value = null
  editor.value = null
  details.value = null
  preview.value = null
  history.value = null
  actionOpen.value = false
  action.value = null
}

async function run(task: (signal: AbortSignal) => Promise<void>) {
  pending?.abort()
  const current = new AbortController()
  pending = current
  busy.value = true
  error.value = null
  try {
    await task(current.signal)
  } catch (cause) {
    if (!current.signal.aborted) error.value = cause
  } finally {
    if (pending === current) busy.value = false
  }
}

const loadRules = (offset: number, signal: AbortSignal) =>
  session.read(() => adminApi.regexGrantRules(props.subject, offset, signal), signal)

async function refresh(offset = rules.value?.offset ?? 0) {
  await run(async (signal) => {
    const identity = props.subject
    rules.value = await loadRules(offset, signal)
    if (owner.value && !options.value) {
      options.value = await session.read(() => adminApi.regexGrantOptions(signal), signal)
    }
    if (details.value && identity === props.subject) {
      const updated = rules.value.items.find((row) => row.id === details.value?.id)
      if (updated) await loadDetails(updated, signal, history.value?.offset ?? 0)
      else details.value = null
    }
  })
}

watch(
  [open, () => props.subject],
  ([visible]) => {
    reset()
    if (visible) void refresh(0)
  },
  { immediate: true },
)
onScopeDispose(reset)
watch([() => draft.schema, () => draft.pattern], () => {
  preview.value = null
})

function start(rule: RegexGrantRule | 'new') {
  details.value = null
  editor.value = rule
  notice.value = ''
  error.value = null
  preview.value = null
  Object.assign(
    draft,
    rule === 'new'
      ? { schema: '', pattern: '' }
      : {
          schema: rule.schema,
          pattern: rule.active_pattern ?? rule.requested_pattern ?? '',
        },
  )
}

async function showPreview(offset = 0) {
  if (!ready.value) return
  await run(async (signal) => {
    const app = editor.value === 'new' ? null : editor.value?.app_id
    const payload = app ? { ...draft, app_id: app } : { ...draft }
    preview.value = await session.change(
      (csrf) => adminApi.previewRegexGrants(props.subject, payload, offset, csrf, signal),
      signal,
      'manageRegexGrants',
    )
  })
}

async function submit() {
  const target = editor.value
  if (!target || !preview.value || !ready.value) return
  await run(async (signal) => {
    await session.change(
      (csrf) =>
        target === 'new'
          ? adminApi.createRegexGrantRule(props.subject, draft, csrf, signal)
          : adminApi.changeRegexGrantRule(props.subject, target.id, draft.pattern, csrf, signal),
      signal,
      'manageRegexGrants',
    )
    editor.value = null
    preview.value = null
    notice.value = '已保存规则，不发起 OA。目录同步成功后会补齐匹配对象。'
    rules.value = await loadRules(0, signal)
  })
}

async function loadDetails(rule: RegexGrantRule, signal: AbortSignal, historyOffset = 0) {
  history.value = await session.read(
    () => adminApi.regexGrantRequests(props.subject, rule.id, historyOffset, signal),
    signal,
  )
  details.value = rule
}

function showDetails(rule: RegexGrantRule, historyOffset = 0) {
  editor.value = null
  return run((signal) => loadDetails(rule, signal, historyOffset))
}

function startAction(target: Action) {
  action.value = target
  actionOpen.value = true
}

async function perform(signal: AbortSignal) {
  const target = action.value
  if (!target) return false
  await session.change(
    (csrf) => adminApi.disableRegexGrantRule(props.subject, target.rule.id, csrf, signal),
    signal,
    'manageRegexGrants',
  )
}

function acted() {
  notice.value = '规则已停用。'
  action.value = null
  void refresh()
}
</script>

<template>
  <RecordSheet
    v-model:open="open"
    wide
    title="正则授权"
    :description="`${subjectLabels[subject.subject_type]} · ${subject.name}。所有者保存的规则不走 OA，目录同步后自动授权。`"
  >
    <ErrorNotice :error="error" />
    <div v-if="notice" role="status" class="rounded-lg border bg-accent p-3 text-sm">
      {{ notice }}
    </div>
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="font-semibold">规则</h3>
      <div class="flex gap-2">
        <Button type="button" size="sm" variant="outline" :disabled="busy" @click="refresh()"
          >刷新状态</Button
        >
        <Button
          v-if="owner"
          type="button"
          size="sm"
          :disabled="busy || !appOptions.length || !schemaOptions.length"
          @click="start('new')"
          >新建规则</Button
        >
      </div>
    </div>
    <p
      v-if="owner && options && (!appOptions.length || !schemaOptions.length)"
      class="text-sm text-muted-foreground"
    >
      没有可用的应用令牌或允许自动授权的 Schema。已有规则仍可查看和停用。
    </p>
    <p
      v-if="rules?.items[0]?.catalog_status === 'failed'"
      role="status"
      class="rounded-lg border p-3 text-sm"
    >
      最近目录扫描失败。自动授权保持现状，待下一轮成功扫描重试。
    </p>
    <section
      v-if="editor && owner"
      class="grid gap-4 rounded-lg border bg-card p-4"
      aria-label="正则规则表单"
    >
      <h4 class="font-medium">{{ editor === 'new' ? '新建规则' : '修改或重新启用规则' }}</h4>
      <form class="grid gap-3" @submit.prevent="submit">
        <fieldset :disabled="busy" class="grid min-w-0 gap-3 sm:grid-cols-2">
          <FieldControl name="regex-grant-schema" label="Schema">
            <template #default="{ id }">
              <select
                :id="id"
                v-model="draft.schema"
                class="field-select"
                :disabled="editor !== 'new'"
              >
                <option value="">请选择</option>
                <option v-for="schema in schemaOptions" :key="schema" :value="schema">
                  {{ schema }}
                </option>
              </select>
            </template>
          </FieldControl>
          <FieldControl
            v-model="draft.pattern"
            name="regex-grant-pattern"
            label="对象名正则"
            placeholder="^sales_2026_[0-9]{2}$"
            :maxlength="256"
            autocomplete="off"
          />
        </fieldset>
        <p class="text-sm text-muted-foreground">
          区分大小写，匹配完整对象名。保存后为该主体自动授权全部当前及未来匹配的对象，不发起 OA。
        </p>
        <div class="flex flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            :disabled="busy || !ready"
            @click="showPreview()"
            >预览匹配</Button
          >
          <Button type="submit" size="sm" :disabled="busy || !preview">保存规则</Button>
          <Button type="button" size="sm" variant="ghost" :disabled="busy" @click="editor = null"
            >取消</Button
          >
        </div>
      </form>
      <div v-if="preview" class="grid gap-2">
        <p v-if="editor === 'new' && preview.total" class="text-sm text-muted-foreground">
          保存后将为该主体自动授权全部匹配对象。
        </p>
        <ul
          v-if="preview.items.length"
          class="divide-y rounded-md border text-sm"
          aria-label="匹配的对象"
        >
          <li
            v-for="item in preview.items"
            :key="item.object_name"
            class="flex flex-wrap items-center gap-2 p-2"
          >
            <span class="font-mono break-all">{{ item.object_name }}</span>
            <span class="text-muted-foreground"
              >{{ kindLabel(item.kind) }} · {{ previewLabels[item.state]
              }}{{ item.previously_revoked ? ' · 曾撤销' : '' }}</span
            >
          </li>
        </ul>
        <p v-else class="text-sm text-muted-foreground">
          当前没有匹配对象；仍可为未来匹配对象保存规则。
        </p>
        <RegexGrantPagination :page="preview" :disabled="busy" @page="showPreview" />
      </div>
    </section>
    <RegexGrantTable v-if="rules?.items.length" :rules="rules.items">
      <template #actions="{ rule }">
        <Button
          type="button"
          size="sm"
          variant="outline"
          :disabled="busy"
          @click="showDetails(rule)"
          >查看审批历史</Button
        >
        <Button
          v-if="owner && rule.schema_allowed && hasToken(rule)"
          type="button"
          size="sm"
          variant="outline"
          :disabled="busy || rule.oa_status === 'pending' || !!rule.approved_pattern"
          @click="start(rule)"
          >修改 / 重新启用</Button
        >
        <Button
          v-if="
            owner && (rule.active_pattern || rule.approved_pattern || rule.oa_status === 'pending')
          "
          type="button"
          size="sm"
          variant="ghost"
          :disabled="busy"
          @click="startAction({ kind: 'disable', rule })"
          >停用</Button
        >
      </template>
    </RegexGrantTable>
    <p v-else-if="rules" class="text-sm text-muted-foreground">此主体尚未配置正则授权规则。</p>
    <p v-else-if="busy" role="status" class="text-sm text-muted-foreground">正在读取规则…</p>
    <RegexGrantPagination v-if="rules" :page="rules" :disabled="busy" @page="refresh" />
    <section
      v-if="details"
      class="grid min-w-0 gap-3 rounded-lg border p-4 text-sm"
      aria-label="审批历史"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="font-semibold break-all">{{ details.schema }} · 审批历史</h4>
        <Button size="sm" variant="ghost" @click="details = null">关闭详情</Button>
      </div>
      <p class="break-all text-muted-foreground">规则 ID：{{ details.id }}</p>
      <template v-if="history">
        <h5 class="font-medium">飞书 OA 申请</h5>
        <ul v-if="history.items.length" class="divide-y rounded-md border">
          <li v-for="entry in history.items" :key="entry.id" class="grid gap-1 p-2">
            <p>
              版本 {{ entry.generation }} ·
              {{ entry.operation === 'restore' ? '历史排除恢复' : '规则设置' }} ·
              {{ oaStatusLabel(entry.status) }}
            </p>
            <code class="break-all">{{
              entry.operation === 'restore' ? entry.object_name : entry.pattern
            }}</code>
            <p class="break-all text-muted-foreground">
              {{ displayTime(entry.created_at)
              }}<template v-if="entry.oa_instance_code"> · {{ entry.oa_instance_code }}</template>
            </p>
            <p v-if="entry.oa_error" class="text-destructive">{{ entry.oa_error }}</p>
          </li>
        </ul>
        <p v-else class="text-muted-foreground">没有飞书 OA 申请记录。</p>
        <RegexGrantPagination
          :page="history"
          :disabled="busy"
          @page="(offset) => details && showDetails(details, offset)"
        />
      </template>
    </section>
  </RecordSheet>
  <ActionDialog
    v-if="action"
    v-model:open="actionOpen"
    :title="actions[action.kind].title"
    :description="actions[action.kind].description"
    :submit-label="actions[action.kind].title"
    destructive
    :submit="perform"
    @saved="acted"
  />
</template>
