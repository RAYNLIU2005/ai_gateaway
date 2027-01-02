<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import RecordSheet from '@/components/RecordSheet.vue'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import FieldControl from '@/components/FieldControl.vue'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { adminApi } from '@/lib/api'
import type { FeishuSubject, GrantedSubjectObject } from '@/lib/contracts'
import { displayTime, grantSourceLabel, kindLabel, subjectLabels } from '@/lib/display'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { objectLabel } from '@/lib/validation'

const props = defineProps<{ subject: FeishuSubject }>()
const keyword = ref('')
const appliedSearch = ref('')
const canRevoke = computed(() => may('revokeGrant'))
type Revocation =
  { row: GrantedSubjectObject; directOnly?: boolean } | { ids: GrantedSubjectObject['id'][] }
const revoking = shallowRef<Revocation | null>(null)
const selection = ref(new Set<GrantedSubjectObject['id']>())
const revokeOpen = ref(false)
const sourceRow = shallowRef<GrantedSubjectObject | null>(null)
const notice = ref('')
watch(
  () => props.subject,
  () => {
    clearSearch()
    revokeOpen.value = false
    revoking.value = null
    notice.value = ''
    selection.value.clear()
  },
)
const grants = usePage('subject-object-grants', {
  grantSubject: () => props.subject,
  grantSearch: appliedSearch,
})
const pageItems = computed(() => grants.page.value?.items ?? [])
const pageChecked = computed(() => {
  if (!selection.value.size) return false
  return selection.value.size === pageItems.value.length ? true : 'indeterminate'
})
watch(grants.page, () => selection.value.clear())
watch(canRevoke, (allowed) => {
  if (!allowed) {
    revokeOpen.value = false
    revoking.value = null
    selection.value.clear()
  }
})
const columns: Column<GrantedSubjectObject>[] = [
  { key: 'schema', title: 'Schema', mono: true, value: (row) => row.schema },
  { key: 'object_name', title: '对象名', mono: true, value: (row) => row.object_name },
  { key: 'kind', title: '类型', value: (row) => kindLabel(row.kind) },
  { key: 'source', title: '来源', value: grantSourceLabel },
  { key: 'updated_at', title: '更新时间', value: (row) => displayTime(row.updated_at) },
]

function search() {
  appliedSearch.value = keyword.value.trim()
}

function clearSearch() {
  keyword.value = ''
  search()
}

function choose(row: GrantedSubjectObject, checked: boolean) {
  if (checked) selection.value.add(row.id)
  else selection.value.delete(row.id)
}

function choosePage(checked: boolean) {
  selection.value = new Set(checked ? pageItems.value.map((row) => row.id) : [])
}

function startRevoke(target: Revocation) {
  notice.value = ''
  revoking.value = target
  revokeOpen.value = true
}

async function revoke(signal: AbortSignal) {
  const target = revoking.value
  if (!target) return false
  const { subject_type, subject_id } = props.subject
  if ('row' in target && target.directOnly) {
    const version = target.row.updated_at
    if (!version) return false
    await session.change(
      (csrf) => adminApi.removeDirect(target.row.id, version, csrf, signal),
      signal,
      'revokeGrant',
    )
    return
  }
  await session.change(
    (csrf) =>
      'row' in target
        ? adminApi.revokeGrant(target.row.id, csrf, signal)
        : adminApi.revokeSubjectGrants(subject_type, subject_id, target.ids, csrf, signal),
    signal,
    'revokeGrant',
  )
}

function revoked() {
  const target = revoking.value
  sourceRow.value = null
  revoking.value = null
  selection.value.clear()
  notice.value =
    target && 'ids' in target
      ? `所选 ${target.ids.length} 条授权已移除。`
      : target?.directOnly
        ? '直接来源已移除，正则来源保留。'
        : '对象授权已移除。'
  void grants.reload()
}

const revokeDescription = computed(() => {
  const target = revoking.value
  if (!target) return ''
  if ('ids' in target) {
    return `移除 ${subjectLabels[props.subject.subject_type]}「${props.subject.name}」所选的 ${target.ids.length} 条授权。所选对象的全部授权来源将撤销，扫描不会自动加回。其他授权和历史记录保留。`
  }
  const row = target.row
  if (target.directOnly)
    return `移除 ${objectLabel(row)} 的直接授权后，仍保留 ${row.regex_rule_ids.length} 个正则来源，对象权限继续生效。`
  return `移除 ${props.subject.name} 对 ${objectLabel(row)} 的授权。撤销该主体和对象的全部来源，扫描不会自动加回。其他对象和历史记录保留。`
})
</script>

<template>
  <section class="console-panel space-y-4" aria-label="有效对象权限">
    <p
      v-if="notice"
      role="status"
      class="rounded-lg border bg-accent px-4 py-3 text-sm text-accent-foreground"
    >
      {{ notice }}
    </p>
    <form
      class="flex flex-wrap items-end gap-2"
      role="search"
      aria-label="搜索已授权对象"
      @submit.prevent="search"
    >
      <FieldControl
        v-model="keyword"
        class="w-full sm:w-72"
        name="granted-object-search"
        label="关键词"
        type="search"
        placeholder="Schema、对象名或 Schema.对象名"
        autocomplete="off"
        :maxlength="127"
      />
      <Button type="submit" variant="outline">搜索</Button>
      <Button
        type="button"
        variant="ghost"
        :disabled="!keyword && !appliedSearch"
        @click="clearSearch"
        >清除搜索</Button
      >
    </form>
    <DataTable
      label="有效对象权限"
      :empty="
        appliedSearch ? '没有匹配的已授权对象，请调整或清除搜索。' : '此主体没有已授权的对象。'
      "
      :source="grants"
      :columns="columns"
      :item-key="(row) => row.id"
      center-actions
    >
      <template v-if="canRevoke" #toolbar>
        <Button
          type="button"
          size="sm"
          variant="destructive"
          :disabled="!selection.size || !grants.page.value"
          @click="startRevoke({ ids: [...selection] })"
          >批量移除（{{ selection.size }}）</Button
        >
      </template>
      <template #cell="{ column, item }">
        <RouterLink
          v-if="column.key === 'object_name'"
          class="console-link"
          :to="{ name: 'objects', query: { schema: item.schema, object_name: item.object_name } }"
          >{{ item.object_name }}</RouterLink
        >
        <template v-else>{{ column.value?.(item) ?? '—' }}</template>
      </template>
      <template v-if="canRevoke" #actionsHeader>
        <div class="flex items-center justify-center gap-2">
          <Checkbox
            :model-value="pageChecked"
            :aria-label="pageChecked === true ? '取消全选本页授权' : '全选本页授权'"
            @update:model-value="(value) => choosePage(value === true)"
          />
          <span>操作</span>
        </div>
      </template>
      <template #actions="{ item }">
        <Checkbox
          v-if="canRevoke"
          class="self-center"
          :model-value="selection.has(item.id)"
          :aria-label="`选择 ${objectLabel(item)} 的授权`"
          @update:model-value="(value) => choose(item, value === true)"
        />
        <Button
          type="button"
          size="sm"
          variant="ghost"
          class="console-link"
          @click="sourceRow = item"
          >查看来源</Button
        >
      </template>
    </DataTable>
    <RecordSheet
      :open="!!sourceRow"
      title="授权来源"
      :description="sourceRow ? `${subject.name} · ${objectLabel(sourceRow)}` : ''"
      @update:open="
        (value) => {
          if (!value) sourceRow = null
        }
      "
    >
      <template v-if="sourceRow">
        <ul class="space-y-2 text-sm" aria-label="当前来源">
          <li v-if="sourceRow.manual_source && sourceRow.approval_id">
            <RouterLink
              class="console-link"
              :to="{ name: 'approvals', query: { approval_id: sourceRow.approval_id } }"
              >审批授权 →</RouterLink
            >
          </li>
          <li v-else-if="sourceRow.manual_source" class="flex items-center justify-between gap-2">
            <span>直接授权</span>
            <Button
              v-if="canRevoke && sourceRow.updated_at && sourceRow.regex_rule_ids.length"
              size="sm"
              variant="outline"
              @click="startRevoke({ row: sourceRow, directOnly: true })"
              >移除直接来源</Button
            >
          </li>
          <li v-for="rule in sourceRow.regex_rule_ids" :key="rule">
            <RouterLink
              class="console-link"
              :to="{
                name: 'feishu-subjects',
                query: {
                  record_id: subject.subject_id,
                  subject_type: subject.subject_type,
                  tab: 'regex',
                },
              }"
              >正则规则 {{ rule }}</RouterLink
            >
          </li>
        </ul>
        <p class="console-note">最后一个有效来源移除后，对象权限才会失效。</p>
        <Button
          v-if="canRevoke"
          variant="outline"
          class="text-destructive"
          @click="startRevoke({ row: sourceRow })"
          >移除对象全部授权</Button
        >
      </template>
    </RecordSheet>
    <ActionDialog
      v-if="canRevoke"
      v-model:open="revokeOpen"
      :title="
        revoking && 'ids' in revoking
          ? '批量移除对象授权'
          : revoking?.directOnly
            ? '撤销影响预览'
            : '移除对象授权'
      "
      :description="revokeDescription"
      submit-label="确认移除"
      destructive
      :submit="revoke"
      @saved="revoked"
    />
  </section>
</template>
