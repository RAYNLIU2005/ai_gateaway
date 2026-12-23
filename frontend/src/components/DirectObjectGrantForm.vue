<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import ErrorNotice from '@/components/ErrorNotice.vue'
import FieldControl from '@/components/FieldControl.vue'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { adminApi } from '@/lib/api'
import type {
  DirectGrantResult,
  FeishuSubject,
  GrantScope,
  CatalogObject,
  CatalogGrantStatus,
} from '@/lib/contracts'
import {
  buildDirectGrantInput,
  canSelectGrantObject,
  grantReviewCount,
  grantScopeKey,
  initialGrantScope,
  updateGrantSelection,
  updateGrantPageSelection,
} from '@/lib/direct-object-grants'
import { appCapabilities, appStatuses } from '@/lib/contracts'
import { kindLabel, subjectLabels } from '@/lib/display'
import { session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { limits, objectKey, objectLabel } from '@/lib/validation'

const props = defineProps<{ subject: FeishuSubject }>()
const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ saved: [result: DirectGrantResult] }>()
const scopes = shallowRef<GrantScope[]>([])
const scopeKey = ref('')
const loading = ref(false)
const scopeError = shallowRef<unknown>(null)
const reload = ref(0)
const selection = shallowRef(new Map<string, CatalogObject>())
const searchInput = ref('')
const schemaInput = ref('')
const pageSizes = [10, 20, 50, 100]
const pageSize = ref(10)
const status = ref<CatalogGrantStatus>('all')
const filters = shallowRef({ schema: '', search: '' })
const confirmed = ref(false)
const savedResult = shallowRef<DirectGrantResult>()
const scope = computed(() => scopes.value.find((item) => grantScopeKey(item) === scopeKey.value))
const catalog = usePage('subject-object-catalog', {
  grantSubject: () => props.subject,
  grantCatalog: () =>
    scope.value ? { app_id: scope.value.app_id, grant_status: status.value } : undefined,
  limit: pageSize,
  catalogSearch: () => filters.value.search,
  catalogSchema: () => filters.value.schema,
  enabled: computed(() => open.value && !!scope.value),
})
const missingGrantState = computed(
  () =>
    catalog.page.value?.items.some(
      (item) => !item.direct_grant_state || typeof item.granted !== 'boolean',
    ) ?? false,
)
const selectablePage = computed(() => catalog.page.value?.items.filter(canSelectGrantObject) ?? [])
const selectedOnPage = computed(
  () => selectablePage.value.filter((item) => selection.value.has(objectKey(item))).length,
)
const atLimit = computed(() => selection.value.size >= limits.objects)
const pageChecked = computed(() => {
  if (selectedOnPage.value === 0) return false
  return selectedOnPage.value === selectablePage.value.length ? true : 'indeterminate'
})
const pageToggleLabel = computed(() =>
  pageChecked.value === true || (atLimit.value && selectedOnPage.value > 0)
    ? '取消全选本页'
    : '全选本页',
)
const reviewCount = computed(() => grantReviewCount(selection.value))
const body = computed(() =>
  !catalog.page.value || missingGrantState.value
    ? undefined
    : buildDirectGrantInput(scope.value, selection.value, confirmed.value),
)
const grantState: Record<NonNullable<CatalogObject['direct_grant_state']>, string> = {
  registered: '已登记',
  review_required: '待复核登记',
  unsupported: '不可授权：不支持的类型或名称',
}
const columns: Column<CatalogObject>[] = [
  { key: 'schema', title: 'Schema', width: 124, mono: true, value: (row) => row.schema },
  { key: 'object_name', title: '对象名', width: 360, mono: true, value: (row) => row.object_name },
  { key: 'kind', title: '类型', width: 110, value: (row) => kindLabel(row.kind) },
  {
    key: 'status',
    title: '授权状态',
    width: 202,
    value: (row) =>
      row.granted
        ? '已授权'
        : row.direct_grant_state
          ? grantState[row.direct_grant_state]
          : '状态未返回',
  },
]

watch(
  open,
  (visible) => {
    if (visible) {
      selection.value = new Map()
      schemaInput.value = searchInput.value = ''
      status.value = 'all'
      filters.value = { schema: '', search: '' }
      confirmed.value = false
      savedResult.value = undefined
    }
  },
  { immediate: true },
)
watch(
  [open, reload],
  async ([visible], _previous, onCleanup) => {
    scopes.value = []
    scopeKey.value = ''
    scopeError.value = null
    loading.value = visible
    if (!visible) return
    const pending = new AbortController()
    onCleanup(() => pending.abort())
    try {
      const available = await session.read(
        () => adminApi.directGrantScopes(pending.signal),
        pending.signal,
      )
      if (!pending.signal.aborted) {
        scopes.value = available
        scopeKey.value = initialGrantScope(available)
      }
    } catch (error) {
      if (!pending.signal.aborted) scopeError.value = error
    } finally {
      if (!pending.signal.aborted) loading.value = false
    }
  },
  { immediate: true },
)

watch([schemaInput, searchInput, open], ([schema, search, visible], _previous, onCleanup) => {
  if (!visible) return
  const timer = setTimeout(
    () => (filters.value = { schema: schema.trim(), search: search.trim() }),
    250,
  )
  onCleanup(() => clearTimeout(timer))
})
watch(scopeKey, () => {
  selection.value = new Map()
  confirmed.value = false
})
watch(
  () => catalog.page.value,
  (page) => {
    const granted = page?.items.filter(
      (item) => item.granted && selection.value.has(objectKey(item)),
    )
    if (!granted?.length) return
    selection.value = updateGrantPageSelection(selection.value, granted, false)
    confirmed.value = false
  },
)

function choose(item: CatalogObject, checked: boolean) {
  confirmed.value = false
  selection.value = updateGrantSelection(selection.value, item, checked)
}
function choosePage(checked: boolean) {
  confirmed.value = false
  selection.value = updateGrantPageSelection(
    selection.value,
    selectablePage.value,
    checked && !atLimit.value,
  )
}
async function save(signal: AbortSignal) {
  const input = body.value
  if (!input) return false
  const { subject_type, subject_id } = props.subject
  savedResult.value = await session.change(
    (csrf) => adminApi.createDirectGrants(subject_type, subject_id, input, csrf, signal),
    signal,
    'directGrant',
  )
}
function saved() {
  if (savedResult.value) emit('saved', savedResult.value)
}
</script>

<template>
  <ActionDialog
    v-model:open="open"
    title="批量对象授权"
    wide
    :description="`${subjectLabels[subject.subject_type]} · ${subject.name}（${subject.subject_id}）。保存后立即生效，无需审批。`"
    submit-label="保存授权"
    :submit="save"
    :submit-disabled="!body"
    @saved="saved"
  >
    <p v-if="loading" role="status" class="text-sm text-muted-foreground">正在读取可用授权范围…</p>
    <ErrorNotice v-else-if="scopeError" :error="scopeError" />
    <p v-else-if="!scopes.length" role="status" class="text-sm text-muted-foreground">
      没有可用的应用。请启用应用的只读 SQL 能力并签发有效令牌。
    </p>
    <FieldControl v-else-if="scopes.length > 1" name="direct-grant-scope" label="授权应用" required>
      <template #default="{ id }">
        <select :id="id" v-model="scopeKey" class="field-select">
          <option disabled value="">请选择应用</option>
          <option v-for="item in scopes" :key="grantScopeKey(item)" :value="grantScopeKey(item)">
            {{ item.display_name ? `${item.display_name}（${item.app_id}）` : item.app_id }}
          </option>
        </select>
      </template>
    </FieldControl>
    <p v-if="scope" class="rounded-md border px-3 py-2 text-sm break-all">
      {{ scope.display_name || scope.app_id
      }}<template v-if="scope.display_name">（{{ scope.app_id }}）</template>
      <template v-if="scope.status"> · {{ appStatuses[scope.status] }}</template>
      <template v-if="scope.source_id"> · 数据源 {{ scope.source_id }}</template>
      <template v-if="scope.enabled_capabilities?.length">
        · {{ scope.enabled_capabilities.map((key) => appCapabilities[key]).join('、') }}</template
      >
    </p>
    <div v-if="!loading">
      <Button size="sm" variant="outline" type="button" @click="reload++">刷新授权范围</Button>
    </div>
    <div v-if="scope" class="grid min-w-0 gap-2">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <p class="text-sm font-medium">授权对象</p>
        <p class="text-xs text-muted-foreground" aria-live="polite">
          已选择 {{ selection.size }} / {{ limits.objects }} 项
        </p>
      </div>
      <div
        class="grid min-w-0 gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]"
        @keydown.enter.prevent
      >
        <FieldControl
          v-model="schemaInput"
          name="direct-grant-schema"
          label="Schema"
          type="search"
          placeholder="输入完整 Schema，例如 dwd"
          :maxlength="63"
        />
        <FieldControl
          v-model="searchInput"
          name="direct-grant-search"
          label="关键词"
          type="search"
          placeholder="按对象名或 Schema.对象名搜索"
          :maxlength="127"
        />
      </div>
      <p v-if="missingGrantState" role="alert" class="text-sm text-destructive">
        后端未返回授权状态。请升级并重启网关后刷新目录；当前不能保存授权。
      </p>
      <div v-if="selection.size" class="flex flex-wrap gap-1.5" aria-label="已选对象">
        <Button
          v-for="[key, item] in selection"
          :key="key"
          type="button"
          variant="secondary"
          size="sm"
          class="h-auto max-w-full whitespace-normal break-all"
          :aria-label="`移除对象 ${objectLabel(item)}`"
          @click="choose(item, false)"
          >{{ objectLabel(item)
          }}{{ item.direct_grant_state === 'review_required' ? '（待复核）' : '' }} ×</Button
        >
      </div>
      <label v-if="reviewCount" class="flex items-start gap-2 rounded-md border px-3 py-2 text-sm">
        <Checkbox
          class="mt-0.5"
          :model-value="confirmed"
          @update:model-value="(value) => (confirmed = value === true)"
        />
        <span
          >我已复核所选对象及其数据，确认可授予该主体。保存时将登记选中的
          {{ reviewCount }} 个未登记对象，并立即授权。</span
        >
      </label>
      <p class="text-xs text-muted-foreground">
        表头可全选本页可授权对象；超过剩余名额时按顺序选满
        {{ limits.objects }} 项。可拖动分隔线调整列宽，窄屏可横向滚动。
      </p>
      <DataTable
        :source="catalog"
        :columns="columns"
        :item-key="objectKey"
        label="对象目录"
        resizable
        center-actions
        empty="没有找到匹配的对象。"
      >
        <template #toolbar>
          <label class="flex items-center gap-2 text-sm text-muted-foreground">
            授权状态
            <select v-model="status" class="field-select h-8 w-auto py-0">
              <option value="all">全部</option>
              <option value="ungranted">未授权</option>
              <option value="granted">已授权</option>
            </select>
          </label>
          <label class="flex items-center gap-2 text-sm text-muted-foreground">
            每页显示数量
            <select v-model.number="pageSize" class="field-select h-8 w-auto py-0">
              <option v-for="size in pageSizes" :key="size" :value="size">{{ size }} 条</option>
            </select>
          </label>
        </template>
        <template #actionsHeader>
          <div class="grid justify-items-center gap-1">
            <span>操作</span>
            <Checkbox
              :model-value="pageChecked"
              :disabled="!selectablePage.length || (atLimit && !selectedOnPage)"
              :aria-label="pageToggleLabel"
              :title="pageToggleLabel"
              @update:model-value="(value) => choosePage(value === true)"
            />
          </div>
        </template>
        <template #actions="{ item }">
          <Checkbox
            :model-value="item.granted || selection.has(objectKey(item))"
            :disabled="!canSelectGrantObject(item) || (atLimit && !selection.has(objectKey(item)))"
            :aria-label="`选择对象 ${objectLabel(item)}`"
            @update:model-value="(value) => choose(item, value === true)"
          />
        </template>
      </DataTable>
    </div>
  </ActionDialog>
</template>
