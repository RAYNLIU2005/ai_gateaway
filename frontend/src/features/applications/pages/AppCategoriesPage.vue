<script setup lang="ts">
import { reactive, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import ActionDialog from '@/components/ActionDialog.vue'
import DataTable, { type Column } from '@/components/DataTable.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import { Button } from '@/components/ui/button'
import { adminApi } from '@/lib/api'
import type { AppCategory } from '@/lib/contracts'
import { displayTime } from '@/lib/display'
import { may, session } from '@/lib/session'
import { usePage } from '@/lib/use-page'
import { limits, requiredFields, type FieldErrors } from '@/lib/validation'

const records = usePage('app-categories')
const editable = ref(may('manageAppCategories'))
const open = ref(false)
const deleteOpen = ref(false)
const editing = shallowRef<AppCategory | null>(null)
const deleting = shallowRef<AppCategory | null>(null)
const form = reactive({ name: '' })
const errors = ref<FieldErrors>({})
const notice = ref('')

const columns: Column<AppCategory>[] = [
  { key: 'name', title: '分类名称', value: (row) => row.name },
  { key: 'app_count', title: '应用数量', value: (row) => String(row.app_count) },
  { key: 'created_at', title: '创建时间', value: (row) => displayTime(row.created_at) },
  { key: 'updated_at', title: '更新时间', value: (row) => displayTime(row.updated_at) },
]

function start(row: AppCategory | null = null) {
  editing.value = row
  form.name = row?.name ?? ''
  errors.value = {}
  notice.value = ''
  open.value = true
}

function startDelete(row: AppCategory) {
  deleting.value = row
  deleteOpen.value = true
}

async function save(signal: AbortSignal) {
  errors.value = requiredFields({ name: [form.name, '分类名称', limits.name] })
  if (Object.keys(errors.value).length) return false
  const name = form.name.trim()
  const row = editing.value
  if (row)
    await session.change(
      (csrf) => adminApi.renameAppCategory(row.name, { name }, csrf, signal),
      signal,
      'manageAppCategories',
    )
  else
    await session.change(
      (csrf) => adminApi.createAppCategory({ name }, csrf, signal),
      signal,
      'manageAppCategories',
    )
}

async function remove(signal: AbortSignal) {
  const row = deleting.value
  if (!row) return false
  await session.change(
    (csrf) => adminApi.deleteAppCategory(row.name, csrf, signal),
    signal,
    'manageAppCategories',
  )
}

function saved() {
  notice.value = editing.value ? 'App 分类已重命名。' : 'App 分类已创建。'
  void records.reload()
}

function deleted() {
  notice.value = 'App 分类已删除。'
  deleting.value = null
  void records.reload()
}
</script>

<template>
  <PageTitle
    eyebrow="应用接入"
    title="App 分类管理"
    description="维护应用分类。首页会按这里的分类汇总 SQL 执行情况，应用仍在使用的分类不能删除。"
  >
    <template #actions>
      <Button variant="outline" as-child>
        <RouterLink :to="{ name: 'gateway-apps' }">返回应用列表</RouterLink>
      </Button>
      <Button v-if="editable" @click="start()">新建分类</Button>
    </template>
  </PageTitle>
  <p v-if="notice" role="status" class="rounded-lg border bg-accent px-4 py-3 text-sm">
    {{ notice }}
  </p>
  <DataTable
    label="App 分类"
    empty="尚未创建自定义分类。"
    :source="records"
    :columns="columns"
    :item-key="(row) => row.name"
  >
    <template v-if="editable" #actions="{ item }">
      <Button
        size="sm"
        variant="ghost"
        :disabled="item.name === '未分类'"
        :aria-label="`编辑分类 ${item.name}`"
        @click="start(item)"
        >编辑</Button
      >
      <Button
        size="sm"
        variant="ghost"
        class="text-destructive"
        :disabled="item.name === '未分类'"
        :aria-label="`删除分类 ${item.name}`"
        @click="startDelete(item)"
        >删除</Button
      >
    </template>
  </DataTable>
  <ActionDialog
    v-if="editable"
    v-model:open="open"
    :title="editing ? '编辑 App 分类' : '新建 App 分类'"
    :description="editing ? `重命名分类 ${editing.name}。` : '创建一个供飞书应用连接选择的分类。'"
    :submit-label="editing ? '保存' : '创建'"
    :submit="save"
    @saved="saved"
  >
    <FieldControl
      v-model="form.name"
      name="app-category-name"
      label="分类名称"
      :maxlength="100"
      :error="errors.name"
      required
    />
    <p class="text-xs text-muted-foreground">“未分类”是系统默认分类，不能重命名或删除。</p>
  </ActionDialog>
  <ActionDialog
    v-if="editable"
    v-model:open="deleteOpen"
    title="删除 App 分类"
    :description="`确认删除分类 ${deleting?.name ?? ''}？只有没有应用使用的分类才能删除。`"
    submit-label="删除分类"
    destructive
    :submit="remove"
    @saved="deleted"
  />
</template>
