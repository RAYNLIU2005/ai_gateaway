<script setup lang="ts">
import { computed, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue'
import ActionDialog from '@/components/ActionDialog.vue'
import ErrorNotice from '@/components/ErrorNotice.vue'
import FieldControl from '@/components/FieldControl.vue'
import RecordSheet from '@/components/RecordSheet.vue'
import RegexGrantPagination from '@/components/RegexGrantPagination.vue'
import { Button } from '@/components/ui/button'
import { adminApi } from '@/lib/api'
import type {
  FeishuSubject,
  Page,
  RegexGrantDraft,
  RegexGrantExclusion,
  RegexGrantOptions,
  RegexGrantPreview,
  RegexGrantRequest,
  RegexGrantRule,
} from '@/lib/contracts'
import {
  displayTime,
  kindLabel,
  oaStatusLabel,
  regexRuleStatus,
  subjectLabels,
} from '@/lib/display'
import { may, session } from '@/lib/session'

const props = defineProps<{ subject: FeishuSubject }>()
const open = defineModel<boolean>('open', { required: true })
const owner = computed(() => may('manageRegexGrants'))
const operator = computed(() => may('revokeGrant'))
const rules = shallowRef<Page<RegexGrantRule> | null>(null)
const options = shallowRef<RegexGrantOptions | null>(null)
const preview = shallowRef<Page<RegexGrantPreview> | null>(null)
const exclusions = shallowRef<Page<RegexGrantExclusion> | null>(null)
const history = shallowRef<Page<RegexGrantRequest> | null>(null)
const editor = shallowRef<RegexGrantRule | 'new' | null>(null)
const details = shallowRef<RegexGrantRule | null>(null)
const draft = reactive<RegexGrantDraft>({ app_id: '', schema: '', pattern: '' })
const initialExclusions = ref(new Set<string>())
const objectName = ref('')
const busy = ref(false)
const notice = ref('')
const error = shallowRef<unknown>(null)
let pending: AbortController | undefined

type Action =
  | { kind: 'disable'; rule: RegexGrantRule }
  | { kind: 'exclude' | 'restore'; rule: RegexGrantRule; object: string }
const action = shallowRef<Action | null>(null)
const actionOpen = ref(false)
const actions = {
  disable: {
    title: '停用规则',
    description: '立即撤掉此规则的授权来源并取消待批变更。其他规则和人工来源不受影响。',
  },
  exclude: {
    title: '排除自动授权',
    description: '此对象将不再受该应用和主体范围内的任何正则规则自动授权。人工授权保持不变。',
  },
  restore: {
    title: '解除排除',
    description: '解除后，同一范围内生效的规则可以再次自动授权该对象。',
  },
}
const previewLabels = { effective: '已授权', will_grant: '同步后新增', excluded: '已排除' }
const appOptions = computed(() => options.value?.apps ?? [])
const schemaOptions = computed(() => options.value?.schemas ?? [])
const ready = computed(() => Boolean(draft.app_id && draft.schema && draft.pattern))
const validObjectName = computed(() => /^[a-z_][a-z0-9_]{0,62}$/.test(objectName.value))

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
  preview.value = exclusions.value = history.value = null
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
      if (updated) await loadDetails(updated, signal)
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
watch([() => draft.app_id, () => draft.schema, () => draft.pattern], () => {
  preview.value = null
  initialExclusions.value.clear()
})

function start(rule: RegexGrantRule | 'new') {
  details.value = null
  editor.value = rule
  notice.value = ''
  error.value = null
  preview.value = null
  initialExclusions.value.clear()
  Object.assign(
    draft,
    rule === 'new'
      ? {
          app_id: appOptions.value.length === 1 ? (appOptions.value[0] ?? '') : '',
          schema: '',
          pattern: '',
        }
      : {
          app_id: rule.app_id,
          schema: rule.schema,
          pattern: rule.active_pattern ?? rule.requested_pattern ?? '',
        },
  )
}

async function showPreview(offset = 0) {
  if (!ready.value) return
  await run(async (signal) => {
    const payload = { ...draft }
    preview.value = await session.change(
      (csrf) => adminApi.previewRegexGrants(props.subject, payload, offset, csrf, signal),
      signal,
      'manageRegexGrants',
    )
  })
}

function markExclusion(name: string, checked: boolean) {
  if (checked && initialExclusions.value.size < 100) initialExclusions.value.add(name)
  else if (!checked) initialExclusions.value.delete(name)
}

async function submit() {
  const target = editor.value
  if (!target || !preview.value || !ready.value) return
  await run(async (signal) => {
    const payload = { ...draft, exclude_objects: [...initialExclusions.value] }
    await session.change(
      (csrf) =>
        target === 'new'
          ? adminApi.createRegexGrantRule(props.subject, payload, csrf, signal)
          : adminApi.changeRegexGrantRule(props.subject, target.id, payload.pattern, csrf, signal),
      signal,
      'manageRegexGrants',
    )
    editor.value = null
    preview.value = null
    notice.value = '已保存规则，不发起 OA。目录同步成功后会补齐匹配对象。'
    rules.value = await loadRules(0, signal)
  })
}

async function loadDetails(
  rule: RegexGrantRule,
  signal: AbortSignal,
  exclusionOffset = 0,
  historyOffset = 0,
) {
  const [excluded, requested] = await Promise.all([
    session.read(
      () => adminApi.regexGrantExclusions(props.subject, rule.id, exclusionOffset, signal),
      signal,
    ),
    session.read(
      () => adminApi.regexGrantRequests(props.subject, rule.id, historyOffset, signal),
      signal,
    ),
  ])
  details.value = rule
  exclusions.value = excluded
  history.value = requested
}

function showDetails(rule: RegexGrantRule, exclusionOffset = 0, historyOffset = 0) {
  editor.value = null
  if (details.value?.id !== rule.id) objectName.value = ''
  return run((signal) => loadDetails(rule, signal, exclusionOffset, historyOffset))
}

function startAction(target: Action) {
  action.value = target
  actionOpen.value = true
}

async function perform(signal: AbortSignal) {
  const target = action.value
  if (!target) return false
  const subject = props.subject
  const id = target.rule.id
  await session.change(
    (csrf) => {
      if (target.kind === 'disable')
        return adminApi.disableRegexGrantRule(subject, id, csrf, signal)
      if (target.kind === 'exclude')
        return adminApi.excludeRegexGrant(subject, id, target.object, csrf, signal)
      return adminApi.restoreRegexGrant(subject, id, target.object, csrf, signal).then(() => {})
    },
    signal,
    target.kind === 'exclude' ? 'revokeGrant' : 'manageRegexGrants',
  )
}

function acted() {
  notice.value =
    action.value?.kind === 'restore'
      ? '已解除排除，目录同步成功后会补齐授权。'
      : action.value?.kind === 'disable'
        ? '规则已停用。'
        : '对象已排除自动授权。'
  objectName.value = ''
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
          <FieldControl name="regex-grant-app" label="应用">
            <template #default="{ id }">
              <select
                :id="id"
                v-model="draft.app_id"
                class="field-select"
                :disabled="editor !== 'new'"
              >
                <option value="">请选择</option>
                <option v-for="app in appOptions" :key="app" :value="app">{{ app }}</option>
              </select>
            </template>
          </FieldControl>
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
          <div class="sm:col-span-2">
            <FieldControl
              v-model="draft.pattern"
              name="regex-grant-pattern"
              label="对象名正则"
              placeholder="^sales_2026_[0-9]{2}$"
              :maxlength="256"
              autocomplete="off"
            />
          </div>
        </fieldset>
        <p class="text-sm text-muted-foreground">
          区分大小写，匹配完整对象名。保存后自动授权当前及未来匹配的对象，不发起 OA。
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
          可在提交前排除指定对象。排除适用于同范围的所有规则，保留人工授权。（已选
          {{ initialExclusions.size }} / 100）
        </p>
        <ul
          v-if="preview.items.length"
          class="divide-y rounded-md border text-sm"
          aria-label="匹配的对象"
        >
          <li
            v-for="item in preview.items"
            :key="item.object_name"
            class="flex flex-wrap items-center justify-between gap-2 p-2"
          >
            <div class="min-w-0">
              <span class="font-mono break-all">{{ item.object_name }}</span>
              <span class="ml-2 text-muted-foreground"
                >{{ kindLabel(item.kind) }} · {{ previewLabels[item.state]
                }}{{ item.previously_revoked ? ' · 曾撤销' : '' }}</span
              >
            </div>
            <label
              v-if="editor === 'new' && item.state !== 'excluded'"
              class="flex items-center gap-2"
            >
              <input
                type="checkbox"
                :checked="initialExclusions.has(item.object_name)"
                :aria-label="`排除 ${item.object_name}`"
                :disabled="
                  busy ||
                  (initialExclusions.size >= 100 && !initialExclusions.has(item.object_name))
                "
                @change="
                  markExclusion(item.object_name, ($event.target as HTMLInputElement).checked)
                "
              />
              排除
            </label>
          </li>
        </ul>
        <p v-else class="text-sm text-muted-foreground">
          当前没有匹配对象；仍可为未来匹配对象保存规则。
        </p>
        <RegexGrantPagination :page="preview" :disabled="busy" @page="showPreview" />
      </div>
    </section>
    <ul v-if="rules?.items.length" class="grid gap-2" aria-label="主体正则规则">
      <li
        v-for="rule in rules.items"
        :key="rule.id"
        class="grid min-w-0 gap-2 rounded-lg border p-3 text-sm"
      >
        <div class="flex flex-wrap justify-between gap-2">
          <b class="break-all">{{ rule.schema }} · {{ rule.app_id }}</b>
          <span class="rounded-md bg-muted px-2 py-0.5">{{ regexRuleStatus(rule) }}</span>
        </div>
        <p v-if="rule.active_pattern" class="break-all">
          生效版本 {{ rule.active_generation }}：<code>{{ rule.active_pattern }}</code>
        </p>
        <p
          v-if="
            rule.requested_pattern &&
            (!rule.active_pattern || rule.oa_status === 'pending' || rule.approved_pattern)
          "
          class="break-all"
        >
          申请表达式：<code>{{ rule.requested_pattern }}</code>
        </p>
        <p class="text-muted-foreground">
          最近对账：{{ displayTime(rule.last_sync_at) }} · {{ oaStatusLabel(rule.oa_status) }}
        </p>
        <p v-if="rule.oa_error" class="text-destructive">审批同步异常：{{ rule.oa_error }}</p>
        <p v-if="rule.last_sync_error" class="text-destructive">
          授权对账失败，未写入部分权限。请检查管理库与审计状态，后台会重试。
        </p>
        <div class="flex flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            :disabled="busy"
            @click="showDetails(rule)"
            >排除与审批历史</Button
          >
          <Button
            v-if="owner && rule.schema_allowed && appOptions.includes(rule.app_id)"
            type="button"
            size="sm"
            variant="outline"
            :disabled="busy || rule.oa_status === 'pending' || !!rule.approved_pattern"
            @click="start(rule)"
            >修改 / 重新启用</Button
          >
          <Button
            v-if="
              owner &&
              (rule.active_pattern || rule.approved_pattern || rule.oa_status === 'pending')
            "
            type="button"
            size="sm"
            variant="ghost"
            :disabled="busy"
            @click="startAction({ kind: 'disable', rule })"
            >停用</Button
          >
        </div>
      </li>
    </ul>
    <p v-else-if="rules" class="text-sm text-muted-foreground">此主体尚未配置正则授权规则。</p>
    <p v-else-if="busy" role="status" class="text-sm text-muted-foreground">正在读取规则…</p>
    <RegexGrantPagination v-if="rules" :page="rules" :disabled="busy" @page="refresh" />
    <section
      v-if="details"
      class="grid min-w-0 gap-3 rounded-lg border p-4 text-sm"
      aria-label="排除与审批历史"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="font-semibold break-all">{{ details.schema }} · 排除与审批历史</h4>
        <Button size="sm" variant="ghost" @click="details = null">关闭详情</Button>
      </div>
      <p class="break-all text-muted-foreground">规则 ID：{{ details.id }}</p>
      <form
        v-if="operator"
        class="flex flex-wrap items-end gap-2"
        @submit.prevent="
          validObjectName && startAction({ kind: 'exclude', rule: details, object: objectName })
        "
      >
        <FieldControl
          v-model="objectName"
          name="regex-excluded-object"
          label="对象名"
          :maxlength="63"
          autocomplete="off"
        />
        <Button type="submit" size="sm" variant="outline" :disabled="busy || !validObjectName"
          >排除自动授权</Button
        >
      </form>
      <template v-if="exclusions">
        <ul
          v-if="exclusions.items.length"
          class="divide-y rounded-md border"
          aria-label="已排除对象"
        >
          <li
            v-for="entry in exclusions.items"
            :key="entry.object_name"
            class="flex flex-wrap items-center justify-between gap-2 p-2"
          >
            <code class="break-all">{{ entry.object_name }}</code>
            <Button
              v-if="
                owner &&
                details.active_pattern &&
                details.schema_allowed &&
                appOptions.includes(details.app_id)
              "
              type="button"
              size="sm"
              variant="outline"
              :disabled="busy || details.oa_status === 'pending' || !!details.approved_pattern"
              @click="startAction({ kind: 'restore', rule: details, object: entry.object_name })"
              >解除排除</Button
            >
          </li>
        </ul>
        <p v-else class="text-muted-foreground">没有自动授权排除项。</p>
        <RegexGrantPagination
          :page="exclusions"
          :disabled="busy"
          @page="(offset) => details && showDetails(details, offset, history?.offset)"
        />
      </template>
      <template v-if="history">
        <h5 class="font-medium">飞书 OA 申请</h5>
        <ul v-if="history.items.length" class="divide-y rounded-md border">
          <li v-for="entry in history.items" :key="entry.id" class="grid gap-1 p-2">
            <p>
              版本 {{ entry.generation }} ·
              {{ entry.operation === 'restore' ? '解除排除' : '规则设置' }} ·
              {{ oaStatusLabel(entry.status) }}
            </p>
            <code class="break-all">{{ entry.object_name ?? entry.pattern }}</code>
            <p class="break-all text-muted-foreground">
              {{ displayTime(entry.created_at)
              }}<template v-if="entry.oa_instance_code"> · {{ entry.oa_instance_code }}</template>
            </p>
            <p v-if="entry.oa_error" class="text-destructive">{{ entry.oa_error }}</p>
          </li>
        </ul>
        <RegexGrantPagination
          :page="history"
          :disabled="busy"
          @page="(offset) => details && showDetails(details, exclusions?.offset, offset)"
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
    :destructive="action.kind !== 'restore'"
    :submit="perform"
    @saved="acted"
  />
</template>
