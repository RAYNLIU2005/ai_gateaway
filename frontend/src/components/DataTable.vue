<script lang="ts">
export interface Column<T> {
  key: string
  title: string
  value?: (item: T) => string | number | null | undefined
  mono?: boolean
  width?: number
}
</script>

<script setup lang="ts" generic="T">
import { computed, ref } from 'vue'
import { Archive, ChevronLeft, ChevronRight, LoaderCircle, RefreshCw } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import type { PageSource } from '@/lib/use-page'
import ErrorNotice from './ErrorNotice.vue'

const props = defineProps<{
  label: string
  empty: string
  source: PageSource<T>
  columns: Column<T>[]
  itemKey: (item: T) => string | number
  resizable?: boolean
  centerActions?: boolean
  preview?: boolean
}>()
const { page, loading, fault, pageSize } = props.source
const pageSizes = [20, 50, 100]
const slots = defineSlots<{
  filters?: () => unknown
  toolbar?: () => unknown
  cell?: (props: { column: Column<T>; item: T }) => unknown
  actionsHeader?: () => unknown
  actions?: (props: { item: T }) => unknown
}>()
const minWidth = 80
const maxWidth = 800
const actionsWidth = 88
const widths = ref<Record<string, number>>({})
const widthOf = (column: Column<T>) => widths.value[column.key] ?? column.width ?? 160
const tableWidth = computed(() =>
  props.columns.reduce(
    (total, column) => total + widthOf(column),
    slots.actions ? actionsWidth : 0,
  ),
)
let drag: { key: string; id: number; x: number; width: number } | undefined

function resize(column: Column<T>, width: number) {
  widths.value[column.key] = Math.min(maxWidth, Math.max(minWidth, Math.round(width)))
}
function startResize(column: Column<T>, event: PointerEvent) {
  if (event.button !== 0 || !event.isPrimary) return
  const handle = event.currentTarget as HTMLElement
  drag = { key: column.key, id: event.pointerId, x: event.clientX, width: widthOf(column) }
  handle.setPointerCapture(event.pointerId)
}
function moveResize(column: Column<T>, event: PointerEvent) {
  if (drag?.key === column.key && drag.id === event.pointerId)
    resize(column, drag.width + event.clientX - drag.x)
}
function endResize(event: PointerEvent) {
  if (drag?.id === event.pointerId) drag = undefined
}
</script>

<template>
  <section
    class="data-panel console-list"
    :class="preview && 'console-table-preview'"
    :aria-label="label"
    :aria-busy="loading"
  >
    <div v-if="$slots.filters" class="console-list-filters"><slot name="filters" /></div>
    <div class="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-3 sm:px-5">
      <div class="flex items-center gap-2">
        <h2 class="font-semibold">{{ label }}</h2>
        <span
          v-if="page && !preview"
          class="rounded-full bg-secondary px-2 py-0.5 text-xs text-muted-foreground"
          >{{ page.total }} 条</span
        >
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <slot name="toolbar" />
        <label
          v-if="pageSize !== undefined && !preview"
          class="flex items-center gap-2 text-sm text-muted-foreground"
        >
          每页显示数量
          <select v-model.number="pageSize" class="field-select h-8 w-auto py-0">
            <option v-for="size in pageSizes" :key="size" :value="size">{{ size }} 条</option>
          </select>
        </label>
        <Button
          v-if="!preview"
          type="button"
          variant="outline"
          size="sm"
          :disabled="loading"
          @click="source.reload()"
          ><RefreshCw aria-hidden="true" />刷新</Button
        >
      </div>
    </div>
    <div v-if="fault" class="space-y-3 px-4 py-6 sm:px-5">
      <ErrorNotice :error="fault" title="无法加载记录" />
      <Button type="button" variant="outline" @click="source.reload()">重试</Button>
    </div>
    <div v-else-if="loading" role="status" class="panel-placeholder">
      <LoaderCircle class="size-5 animate-spin" aria-hidden="true" />正在加载{{ label }}…
    </div>
    <div v-else-if="!page?.items.length" role="status" class="panel-placeholder">
      <Archive v-if="!preview" class="size-7" aria-hidden="true" />
      <p v-if="!preview" class="font-medium text-foreground">暂无{{ label }}</p>
      <p>{{ empty }}</p>
    </div>
    <template v-else>
      <Table
        :class="resizable ? 'table-fixed' : undefined"
        :table-style="resizable ? { width: `max(100%, ${tableWidth}px)` } : undefined"
      >
        <colgroup v-if="resizable">
          <col
            v-for="column in columns"
            :key="column.key"
            :style="{ width: `${widthOf(column)}px` }"
          />
          <col v-if="$slots.actions" :style="{ width: `${actionsWidth}px` }" />
        </colgroup>
        <TableHeader>
          <TableRow>
            <TableHead
              v-for="column in columns"
              :key="column.key"
              scope="col"
              :class="resizable && 'relative whitespace-normal pr-4'"
            >
              {{ column.title }}
              <span
                v-if="resizable"
                role="separator"
                tabindex="0"
                aria-orientation="vertical"
                :aria-label="`调整${column.title}列宽`"
                :aria-valuemin="minWidth"
                :aria-valuemax="maxWidth"
                :aria-valuenow="widthOf(column)"
                class="absolute inset-y-0 right-0 w-3 touch-none cursor-col-resize select-none border-r border-border hover:bg-primary/15 focus-visible:bg-primary/15"
                title="拖动或按左右方向键调整列宽，双击恢复默认"
                @pointerdown.prevent="startResize(column, $event)"
                @pointermove="moveResize(column, $event)"
                @lostpointercapture="endResize"
                @keydown.left.prevent="resize(column, widthOf(column) - 16)"
                @keydown.right.prevent="resize(column, widthOf(column) + 16)"
                @dblclick="delete widths[column.key]"
              />
            </TableHead>
            <TableHead
              v-if="$slots.actions"
              scope="col"
              :class="[
                centerActions ? 'px-2! text-center' : 'text-right',
                resizable && 'sticky right-0 bg-muted',
              ]"
              ><slot name="actionsHeader">操作</slot></TableHead
            >
          </TableRow>
        </TableHeader>
        <TableBody>
          <TableRow v-for="item in page.items" :key="itemKey(item)">
            <TableCell
              v-for="column in columns"
              :key="column.key"
              :class="[
                column.mono && 'font-mono text-xs',
                resizable && 'whitespace-normal break-all',
              ]"
            >
              <slot name="cell" :column="column" :item="item">{{
                column.value?.(item) ?? '—'
              }}</slot>
            </TableCell>
            <TableCell
              v-if="$slots.actions"
              :class="[
                centerActions ? 'px-2! text-center' : 'text-right',
                resizable && 'sticky right-0 bg-card',
              ]"
              ><div class="flex gap-1" :class="centerActions ? 'justify-center' : 'justify-end'">
                <slot name="actions" :item="item" /></div
            ></TableCell>
          </TableRow>
        </TableBody>
      </Table>
      <div
        v-if="!preview"
        class="flex flex-wrap items-center justify-between gap-3 border-t px-4 py-3 text-sm sm:px-5"
      >
        <p class="text-muted-foreground" aria-live="polite">
          第 {{ page.offset + 1 }}–{{ page.offset + page.items.length }} 条，共 {{ page.total }} 条
        </p>
        <div class="flex gap-2" aria-label="分页">
          <Button
            type="button"
            variant="outline"
            size="sm"
            :disabled="page.offset === 0"
            @click="source.previous()"
            ><ChevronLeft aria-hidden="true" />上一页</Button
          >
          <Button
            type="button"
            variant="outline"
            size="sm"
            :disabled="page.offset + page.limit >= page.total"
            @click="source.next()"
            >下一页<ChevronRight aria-hidden="true"
          /></Button>
        </div>
      </div>
    </template>
  </section>
</template>
