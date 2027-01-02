<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import {
  Activity,
  AlertTriangle,
  ChartColumn,
  ClipboardCheck,
  Gauge,
  RefreshCw,
  ShieldCheck,
} from '@lucide/vue'
import { RouterLink } from 'vue-router'
import PageTitle from '@/components/PageTitle.vue'
import ErrorNotice from '@/components/ErrorNotice.vue'
import { Button } from '@/components/ui/button'
import StatusBadge from '@/components/StatusBadge.vue'
import { adminApi } from '@/lib/api'
import { dashboardRanges, successRate } from '@/features/analytics/dashboard'
import type { Dashboard, DashboardRange } from '@/lib/contracts'
import { usePage } from '@/lib/use-page'
import { displayTime } from '@/lib/display'
import { session } from '@/lib/session'

const props = defineProps<{ analytics?: boolean }>()
const range = ref<DashboardRange>('last_7_days')
const refresh = ref(0)
const data = shallowRef<Dashboard | null>(null)
const loading = ref(true)
const error = shallowRef<unknown>(null)

watch(
  [range, refresh],
  async ([period], _, onCleanup) => {
    const controller = new AbortController()
    const { signal } = controller
    onCleanup(() => controller.abort())
    data.value = null
    error.value = null
    loading.value = true
    try {
      const result = await session.read(() => adminApi.dashboard(period, signal), signal)
      if (!signal.aborted) data.value = result
    } catch (cause) {
      if (!signal.aborted) error.value = cause
    } finally {
      if (!signal.aborted) loading.value = false
    }
  },
  { immediate: true },
)

const number = new Intl.NumberFormat('zh-CN')
const percent = new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 1 })
const rate = computed(() => (data.value ? successRate(data.value.counts) : null))
const peak = computed(() => Math.max(1, ...(data.value?.trend ?? []).map(({ total }) => total)))
const hourly = computed(() => data.value?.granularity === 'hour')
const label = (start: string) => (hourly.value ? start.slice(11, 16) : start.slice(5, 10))
const windowFilter = computed(() => ({ started_at: data.value?.start, ended_at: data.value?.end }))
const recent = usePage('sql-requests', {
  limit: 5,
  enabled: () => !!data.value?.end,
  sqlRequestFilter: () => ({ ...windowFilter.value, status: 'exception' }),
})
function drill(extra: Record<string, string> = {}) {
  return { name: 'sql-requests', query: { ...windowFilter.value, ...extra } }
}
type Dimension = 'app' | 'group' | 'person' | 'sender'
function ranked(d: Dimension) {
  return data.value?.usage?.filter((x) => x.dimension === d) ?? []
}
function rankQuery(d: Dimension, key: string): Record<string, string> {
  if (d === 'app') return { app_id: key }
  if (d === 'sender') return { sender_key: key }
  return { subject_key: key, chat_type: d === 'group' ? 'group' : 'p2p' }
}
function bucketEnd(start: string) {
  return new Date(
    Math.min(
      Date.parse(start) + (hourly.value ? 3600000 : 86400000),
      Date.parse(data.value?.end ?? '') || Infinity,
    ),
  ).toISOString()
}
const points = computed(() => {
  const buckets = data.value?.trend ?? []
  const max = Math.max(4, Math.ceil(peak.value / 4) * 4)
  return buckets.map((b, i) => ({
    ...b,
    x: 55 + (i * 520) / Math.max(1, buckets.length - 1),
    y: 190 - (b.total * 158) / max,
  }))
})
const line = computed(() => points.value.map((b) => `${b.x},${b.y}`).join(' '))
const area = computed(() =>
  points.value.length ? `55,190 ${line.value} ${points.value.at(-1)?.x},190` : '',
)
const updatedAt = computed(() =>
  data.value?.end ? `${displayTime(data.value.end)} 更新 · 北京时间` : '统计时间 · 北京时间',
)
const failureCount = computed(() =>
  data.value
    ? data.value.counts.failed + data.value.counts.timed_out + data.value.counts.cancelled
    : 0,
)
const resultRing = computed(() => {
  const counts = data.value?.counts
  if (!counts?.total) return '#e9eef6'
  const success = (counts.succeeded / counts.total) * 100
  const denied = success + (counts.denied / counts.total) * 100
  const failed = denied + (failureCount.value / counts.total) * 100
  return `conic-gradient(#316ff0 0 ${success}%, #e5a53b ${success}% ${denied}%, #d54a62 ${denied}% ${failed}%, #e9eef6 ${failed}% 100%)`
})
const cards = computed(() => {
  const d = data.value
  if (!d) return []
  return props.analytics
    ? [
        {
          label: '请求量',
          value: number.format(d.counts.total),
          hint: '查看明细',
          icon: Activity,
          to: drill(),
        },
        {
          label: '中位耗时',
          value: d.median_ms == null ? '—' : `${number.format(d.median_ms)} ms`,
          hint: '已记录耗时的请求',
          icon: Gauge,
          to: drill(),
        },
        {
          label: 'P95 耗时',
          value: d.p95_ms == null ? '—' : `${number.format(d.p95_ms)} ms`,
          hint: '已记录耗时的请求',
          icon: ChartColumn,
          to: drill(),
        },
        {
          label: '执行失败',
          value: number.format(d.counts.failed),
          hint: `${number.format(d.counts.timed_out)} 次超时`,
          icon: AlertTriangle,
          to: drill({ status: 'failed' }),
        },
      ]
    : [
        {
          label: 'SQL 请求量',
          value: number.format(d.counts.total),
          hint: '全部应用',
          icon: Activity,
          to: drill(),
        },
        {
          label: '执行成功率',
          value: rate.value === null ? '—' : percent.format(rate.value),
          hint: `${number.format(d.counts.succeeded)} 次成功`,
          icon: ShieldCheck,
          tone: 'green',
          to: drill({ status: 'succeeded' }),
        },
        {
          label: '策略与权限拒绝',
          tone: 'amber',
          value: number.format(d.counts.denied),
          hint: `占比 ${d.counts.total ? percent.format(d.counts.denied / d.counts.total) : '—'}`,
          icon: AlertTriangle,
          to: drill({ status: 'denied' }),
        },
        {
          label: '待办审批',
          value: number.format(d.pending_approvals),
          hint: '当前积压 · 全部时间',
          icon: ClipboardCheck,
          to: { name: 'approvals', query: { pending: '1' } },
        },
      ]
})
const rankings = computed(() => {
  const items = (d: Dimension) =>
    ranked(d).map((r) => ({
      key: r.key,
      label: r.label || '未登记名称',
      total: r.total,
      to: drill(rankQuery(d, r.key)),
    }))
  return [
    { name: '应用调用排行', rows: items('app') },
    {
      name: '对象访问排行',
      rows: (data.value?.objects ?? []).map((r) => ({
        key: `${r.schema}.${r.object_name}`,
        label: `${r.schema}.${r.object_name}`,
        total: r.request_count,
        to: drill({ object_ref: `${r.schema}.${r.object_name}`, status: 'succeeded' }),
      })),
    },
    ...(props.analytics
      ? [
          {
            name: '授权主体排行',
            rows: [...items('group'), ...items('person')].sort((a, b) => b.total - a.total),
          },
          { name: '触发用户排行', rows: items('sender') },
        ]
      : []),
  ]
})
</script>

<template>
  <PageTitle
    eyebrow="运行监控"
    :title="analytics ? 'SQL 统计分析' : '运行概览'"
    :description="analytics ? '耗时含已记录耗时的拒绝及超时请求 · 点击排名查看执行明细' : updatedAt"
  >
    <template #actions>
      <div class="console-pill" role="group" aria-label="统计时间范围">
        <button
          v-for="option in dashboardRanges"
          :key="option.value"
          type="button"
          :aria-pressed="range === option.value"
          @click="range = option.value"
        >
          {{ option.label }}
        </button>
      </div>
      <Button
        size="sm"
        variant="ghost"
        :disabled="loading"
        aria-label="刷新统计"
        title="刷新统计"
        @click="refresh++"
        ><RefreshCw aria-hidden="true"
      /></Button>
    </template>
  </PageTitle>
  <ErrorNotice :error="error" title="无法加载统计" />
  <p v-if="loading" class="console-panel" role="status">正在加载统计…</p>
  <div v-else-if="data" class="space-y-[17px]">
    <div class="console-metrics">
      <RouterLink
        v-for="card in cards"
        :key="card.label"
        :to="card.to"
        class="console-panel console-metric"
      >
        <div class="flex items-center justify-between gap-2 text-muted-foreground">
          <span>{{ card.label }}</span><span class="console-metric-icon" :data-tone="card.tone"
            ><component :is="card.icon" class="size-4" aria-hidden="true"
          /></span>
        </div>
        <strong>{{ card.value }}</strong><small class="text-muted-foreground"
          >{{ card.hint }} ↗</small
        >
      </RouterLink>
    </div>
    <div v-if="!analytics" class="console-split">
      <section class="console-panel" aria-label="请求量趋势">
        <div class="flex items-center justify-between gap-2">
          <h2 class="text-base font-semibold">请求量趋势</h2>
          <RouterLink class="console-link" :to="{ name: 'sql-analytics' }">统计分析 ↗</RouterLink>
        </div>
        <div class="overflow-x-auto">
          <svg
            class="console-chart block w-full"
            viewBox="0 0 620 230"
            aria-label="请求量趋势折线图"
          >
            <defs>
              <linearGradient id="gateway-trend-fill" x2="0%" y2="100%">
                <stop stop-color="#3779f7" stop-opacity=".25" />
                <stop offset="1" stop-color="#3779f7" stop-opacity=".015" />
              </linearGradient>
            </defs>
            <g v-for="i in [0, 1, 2, 3, 4]" :key="i">
              <path :d="`M50 ${190 - i * 39.5}h546`" stroke="#e1e8f3" stroke-dasharray="4 4" />
              <text x="42" :y="194 - i * 39.5" text-anchor="end">
                {{ i * Math.max(1, Math.ceil(peak / 4)) }}
              </text>
            </g>
            <polygon :points="area" fill="url(#gateway-trend-fill)" />
            <polyline
              :points="line"
              fill="none"
              stroke="#316ff0"
              stroke-width="3"
              stroke-linejoin="round"
            />
            <g v-for="(p, i) in points" :key="p.start">
              <RouterLink
                v-if="p.total"
                :to="drill({ started_at: p.start, ended_at: bucketEnd(p.start) })"
                :aria-label="`${label(p.start)} · ${p.total} 次`"
              >
                <circle :cx="p.x" :cy="p.y" r="4" fill="white" stroke="#316ff0" stroke-width="3" />
                <text :x="p.x" :y="p.y - 13" text-anchor="middle">
                  {{ number.format(p.total) }}
                </text>
              </RouterLink>
              <text v-if="!hourly || i % 4 === 0" :x="p.x" y="216" text-anchor="middle">
                {{ label(p.start) }}
              </text>
            </g>
          </svg>
        </div>
      </section>
      <section class="console-panel">
        <h2 class="text-base font-semibold">执行结果</h2>
        <div
          class="mx-auto my-5 grid size-[150px] place-items-center rounded-full"
          :style="{ background: resultRing }"
        >
          <div class="grid size-[119px] content-center rounded-full bg-card text-center">
            <b class="text-2xl">{{ number.format(data.counts.total) }}</b><small
              class="text-muted-foreground"
              >总请求</small
            >
          </div>
        </div>
        <div class="flex flex-wrap justify-around gap-2 text-center">
          <RouterLink
            v-for="item in [
              {
                label: '成功',
                total: data.counts.succeeded,
                status: 'succeeded',
                color: '#316ff0',
              },
              { label: '拒绝', total: data.counts.denied, status: 'denied', color: '#a45b05' },
              {
                label: '失败 / 超时 / 取消',
                total: failureCount,
                status: 'execution_error',
                color: '#c62e48',
              },
            ]"
            :key="item.status"
            class="hover:underline"
            :to="drill({ status: item.status })"
            ><small :style="{ color: item.color }">● {{ item.label }}</small
            ><b class="block text-base">{{ number.format(item.total) }}</b></RouterLink
          >
          <RouterLink
            v-if="data.counts.executing"
            class="hover:underline"
            :to="drill({ status: 'executing' })"
            ><small>执行中</small
            ><b class="block text-base">{{ data.counts.executing }}</b></RouterLink
          >
        </div>
      </section>
    </div>
    <section v-if="!analytics" class="console-panel">
      <div class="mb-4 flex flex-wrap justify-between gap-2">
        <h2 class="text-base font-semibold">最近异常</h2>
        <RouterLink class="console-link" :to="drill({ status: 'exception' })"
          >查看全部异常 →</RouterLink
        >
      </div>
      <ErrorNotice :error="recent.fault.value" title="异常请求加载失败" />
      <p v-if="recent.loading.value" role="status">正在读取…</p>
      <p v-else-if="!recent.fault.value && !recent.page.value?.items.length" class="console-empty">
        所选范围内没有异常。
      </p>
      <div v-else-if="recent.page.value?.items.length" class="overflow-x-auto">
        <table class="console-table">
          <thead>
            <tr>
              <th
                v-for="h in [
                  '时间',
                  '执行应用',
                  '授权主体',
                  '触发用户',
                  '状态',
                  '原因',
                  '耗时',
                  '操作',
                ]"
                :key="h"
                scope="col"
              >
                {{ h }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in recent.page.value.items" :key="r.request_id">
              <td>{{ displayTime(r.created_at) }}</td>
              <td>{{ r.app_name || r.agent_name || '未登记应用' }}</td>
              <td>{{ r.subject_name || '—' }}</td>
              <td>{{ r.sender_name || '—' }}</td>
              <td><StatusBadge :value="r.status" /></td>
              <td>{{ r.error_code || '—' }}</td>
              <td>{{ r.elapsed_ms == null ? '—' : `${r.elapsed_ms} ms` }}</td>
              <td>
                <RouterLink class="console-link" :to="drill({ request_id: r.request_id })"
                  >详情 →</RouterLink
                >
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <div class="console-pair">
      <section v-for="ranking in rankings" :key="ranking.name" class="console-panel">
        <div class="flex justify-between">
          <h2 class="text-base font-semibold">{{ ranking.name }}</h2>
          <small class="text-muted-foreground">{{
            ranking.name === '对象访问排行' ? '成功请求' : '请求次数'
          }}</small>
        </div>
        <p v-if="!ranking.rows.length" class="console-empty mt-3">没有可归属记录</p>
        <RouterLink
          v-for="r in ranking.rows.slice(0, 5)"
          :key="r.key"
          :to="r.to"
          class="console-link mt-3 block"
          ><span class="flex justify-between gap-3"
            ><span>{{ r.label }}</span
            ><b>{{ number.format(r.total) }}</b></span
          ><span class="mt-2 block h-[7px] rounded bg-muted" aria-hidden="true"
            ><span
              class="block h-full rounded bg-[#477ef0]"
              :style="{ width: (r.total / (ranking.rows[0]?.total || 1)) * 100 + '%' }" /></span
        ></RouterLink>
      </section>
    </div>
    <section v-if="analytics" class="console-panel overflow-x-auto">
      <h2 class="mb-4 text-base font-semibold">按应用分类汇总</h2>
      <table v-if="data.categories?.length" class="console-table">
        <thead>
          <tr>
            <th
              v-for="h in ['分类', '总请求', '成功', '拒绝', '失败', '成功率']"
              :key="h"
              scope="col"
            >
              {{ h }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in data.categories" :key="r.category">
            <td>
              <RouterLink class="console-link" :to="drill({ app_category: r.category })">{{
                r.category
              }}</RouterLink>
            </td>
            <td>{{ r.total }}</td>
            <td>{{ r.succeeded }}</td>
            <td>{{ r.denied }}</td>
            <td>{{ r.failed }}</td>
            <td>
              {{
                r.total - r.executing ? percent.format(r.succeeded / (r.total - r.executing)) : '—'
              }}
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="console-empty">所选时间范围内没有 SQL 请求。</p>
    </section>
  </div>
</template>
