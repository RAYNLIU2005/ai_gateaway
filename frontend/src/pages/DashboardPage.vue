<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { ArrowUpRight, RefreshCw } from '@lucide/vue'
import { RouterLink } from 'vue-router'
import PageTitle from '@/components/PageTitle.vue'
import ErrorNotice from '@/components/ErrorNotice.vue'
import { Button } from '@/components/ui/button'
import { adminApi } from '@/lib/api'
import { dashboardRanges, successRate } from '@/lib/dashboard'
import type { Dashboard, DashboardRange } from '@/lib/contracts'
import { usePage } from '@/lib/use-page'
import { displayTime, statusLabel } from '@/lib/display'
import { session } from '@/lib/session'

defineProps<{ analytics?: boolean }>()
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
const dimensions = {
  app: '执行应用',
  group: '授权群聊',
  person: '私聊主体',
  sender: '触发用户',
} as const
function ranked(d: keyof typeof dimensions) {
  return data.value?.usage?.filter((x) => x.dimension === d) ?? []
}
function rankQuery(d: keyof typeof dimensions, key: string): Record<string, string> {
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
const metrics = computed(() => {
  const counts = data.value?.counts
  return counts
    ? {
        succeeded: counts.succeeded,
        denied: counts.denied,
        failed: counts.failed,
        timed_out: counts.timed_out,
        cancelled: counts.cancelled,
        executing: counts.executing,
      }
    : null
})
const resultRing = computed(() => {
  const c = data.value?.counts
  if (!c?.total) return '#edf1f7'
  const a = (c.succeeded / c.total) * 100,
    b = a + (c.denied / c.total) * 100,
    d = b + (c.executing / c.total) * 100
  return 'conic-gradient(#316ff0 0 ' + a + '%,#ecab3e 0 ' + b + '%,#a5b4cb 0 ' + d + '%,#ed6272 0)'
})
</script>

<template>
  <PageTitle
    eyebrow="运行监控"
    :title="analytics ? 'SQL 统计分析' : '运行概览'"
    description="查看 SQL 请求趋势、对象使用量和当前待审批数量。"
  >
    <template #actions>
      <div class="w-36">
        <select v-model="range" class="field-select" aria-label="统计时间范围">
          <option v-for="option in dashboardRanges" :key="option.value" :value="option.value">
            {{ option.label }}
          </option>
        </select>
      </div>
      <Button variant="outline" :disabled="loading" @click="refresh++">
        <RefreshCw aria-hidden="true" />刷新
      </Button>
    </template>
  </PageTitle>

  <ErrorNotice :error="error" title="无法加载首页统计" />
  <p
    v-if="loading"
    class="rounded-xl border bg-card p-6 text-sm text-muted-foreground"
    role="status"
  >
    正在加载统计…
  </p>
  <div v-else-if="data" class="space-y-6">
    <dl class="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <div class="rounded-xl border bg-card p-5">
        <dt class="text-sm font-medium text-muted-foreground">SQL 请求</dt>
        <dd class="mt-2 text-3xl font-semibold tabular-nums">
          {{ number.format(data.counts.total) }}
        </dd>
        <dd class="mt-2 text-sm">
          <RouterLink
            :to="drill()"
            class="inline-flex items-center gap-1 underline underline-offset-4"
          >
            查看执行记录 <ArrowUpRight class="size-3.5" aria-hidden="true" />
          </RouterLink>
        </dd>
      </div>
      <div class="rounded-xl border bg-card p-5">
        <dt class="text-sm font-medium text-muted-foreground">成功率</dt>
        <dd class="mt-2 text-3xl font-semibold tabular-nums">
          {{ rate === null ? '—' : percent.format(rate) }}
        </dd>
        <dd class="mt-2 text-sm text-muted-foreground">
          <RouterLink :to="drill({ status: 'succeeded' })"
            >成功请求 ÷ 已结束请求（含被拒绝）</RouterLink
          >
        </dd>
      </div>
      <div class="console-panel">
        <dt class="text-sm text-muted-foreground">策略与权限拒绝</dt>
        <dd class="mt-2 text-3xl font-semibold">{{ number.format(data.counts.denied) }}</dd>
        <dd class="mt-2">
          <RouterLink class="console-link" :to="drill({ status: 'denied' })"
            >查看拒绝原因 ↗</RouterLink
          >
        </dd>
      </div>
      <div class="rounded-xl border bg-card p-5">
        <dt class="text-sm font-medium text-muted-foreground">当前待审批</dt>
        <dd class="mt-2 text-3xl font-semibold tabular-nums">
          {{ number.format(data.pending_approvals) }}
        </dd>
        <dd class="mt-2 flex flex-wrap gap-x-2 text-sm">
          <RouterLink
            :to="{ name: 'approvals', query: { pending: '1' } }"
            class="inline-flex items-center gap-1 underline underline-offset-4"
          >
            查看审批记录 <ArrowUpRight class="size-3.5" aria-hidden="true" />
          </RouterLink>
          <span class="text-muted-foreground">不受时间筛选影响</span>
        </dd>
      </div>
    </dl>

    <div v-if="analytics" class="console-panel flex flex-wrap items-center gap-6">
      <strong>执行耗时</strong
      ><span>中位数 {{ data.median_ms == null ? '—' : number.format(data.median_ms) + ' ms' }}</span
      ><span>P95 {{ data.p95_ms == null ? '—' : number.format(data.p95_ms) + ' ms' }}</span
      ><span class="text-sm text-muted-foreground">仅含已记录耗时的请求</span>
    </div>
    <div v-else class="grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(18rem,1fr)]">
      <section aria-labelledby="trend-heading" class="min-w-0 rounded-xl border bg-card p-5">
        <h2 id="trend-heading" class="text-lg font-semibold">SQL 请求趋势</h2>
        <p class="mt-1 text-sm text-muted-foreground">
          {{ hourly ? '按小时' : '按天' }}统计全部状态的请求量
        </p>
        <dl class="my-4 flex flex-wrap gap-x-4 gap-y-1 text-sm">
          <div
            v-for="[name, count] in [
              ['成功', data.counts.succeeded],
              ['失败', data.counts.failed],
              ['拒绝', data.counts.denied],
              ['超时', data.counts.timed_out],
              ['取消', data.counts.cancelled],
              ['执行中', data.counts.executing],
            ]"
            :key="name"
            class="flex gap-1.5"
          >
            <dt class="text-muted-foreground">{{ name }}</dt>
            <dd class="font-medium tabular-nums">{{ number.format(Number(count)) }}</dd>
          </div>
        </dl>
        <p
          v-if="!data.counts.total"
          class="rounded-md border border-dashed p-5 text-sm text-muted-foreground"
        >
          所选时间范围内没有 SQL 请求。
        </p>
        <div
          v-else
          class="overflow-x-auto rounded-sm focus-visible:outline-2 focus-visible:outline-ring"
          tabindex="0"
          role="region"
          aria-label="请求量柱状图，可横向滚动"
        >
          <ul class="flex min-w-max gap-1.5" role="list">
            <li
              v-for="bucket in data.trend"
              :key="bucket.start"
              class="min-w-11 flex-1 text-center text-xs tabular-nums"
            >
              <RouterLink
                v-if="bucket.total"
                class="console-link"
                :to="drill({ started_at: bucket.start, ended_at: bucketEnd(bucket.start) })"
                >{{ label(bucket.start) }}</RouterLink><span v-else>{{ label(bucket.start) }}</span>
              <div
                class="flex h-32 items-end justify-center border-b px-1 pb-px"
                aria-hidden="true"
              >
                <div
                  class="w-full max-w-14 rounded-t-sm bg-primary/80"
                  :style="{
                    height: bucket.total ? `max(2px, ${(bucket.total / peak) * 100}%)` : '0',
                  }"
                ></div>
              </div>
              <div class="mt-1 font-medium">
                {{ number.format(bucket.total) }}<span class="sr-only"> 个请求</span>
              </div>
            </li>
          </ul>
        </div>
      </section>

      <section class="console-panel">
        <h2 class="text-lg font-semibold">执行结果</h2>
        <div
          class="mx-auto my-4 grid size-36 place-items-center rounded-full"
          :style="{ background: resultRing }"
        >
          <div class="grid size-28 place-items-center rounded-full bg-white text-xl font-semibold">
            {{ number.format(data.counts.total) }}
          </div>
        </div>
        <div class="grid grid-cols-2 gap-2">
          <RouterLink
            v-for="(v, k) in metrics"
            :key="k"
            :to="drill({ status: String(k) })"
            class="console-link"
            >{{ statusLabel(String(k)) }} · {{ number.format(v) }}</RouterLink
          >
        </div>
      </section>
    </div>
    <section v-if="!analytics" class="console-panel">
      <div class="flex justify-between">
        <h2 class="font-semibold">最近异常</h2>
        <RouterLink class="console-link" :to="drill({ status: 'exception' })"
          >查看全部异常 →</RouterLink
        >
      </div>
      <ErrorNotice :error="recent.fault.value" title="异常请求加载失败" />
      <p v-if="recent.loading.value">正在读取…</p>
      <p v-else-if="recent.page.value?.total === 0">所选范围内没有异常。</p>
      <div
        v-for="r in recent.page.value?.items"
        :key="r.request_id"
        class="mt-3 grid grid-cols-2 gap-3 border-t pt-3 text-sm lg:grid-cols-6"
      >
        <span>{{ displayTime(r.created_at) }}</span><span>{{
          r.app_name || r.agent_name || '未登记应用'
        }}</span
        ><span>{{ r.subject_name || '主体未记录' }}</span
        ><span>{{ statusLabel(r.status) }}</span
        ><code class="break-all">{{ r.error_code }}</code
        ><RouterLink class="console-link" :to="drill({ request_id: r.request_id })"
          >请求详情 →</RouterLink
        >
      </div>
    </section>
    <div class="grid gap-4 md:grid-cols-2">
      <template v-for="(name, k) in dimensions" :key="k"
        ><section v-if="analytics || k === 'app' || k === 'group'" class="console-panel">
          <h2 class="font-semibold">{{ name }}排行 · Top 10</h2>
          <p v-if="!ranked(k).length" class="mt-3 text-sm text-muted-foreground">暂无可归属记录</p>
          <RouterLink
            v-for="(r, index) in ranked(k)"
            :key="r.key"
            class="console-link mt-3 block"
            :to="drill(rankQuery(k, r.key))"
            ><div class="flex justify-between">
              <span>{{ index + 1 }} {{ r.label || '未登记名称' }}</span
              ><b>{{ number.format(r.total) }}</b>
            </div>
            <div class="mt-1 h-1.5 rounded bg-muted">
              <div
                class="h-full rounded bg-primary/80"
                :style="{ width: (r.total / (ranked(k)[0]?.total || 1)) * 100 + '%' }"
              ></div></div
          ></RouterLink></section
      ></template>
    </div>
    <p class="text-xs text-muted-foreground">
      身份排行仅统计有令牌关联且具有对应身份快照的请求。目录名称与分类按当前值展示。
    </p>
    <section aria-labelledby="categories-heading" class="rounded-xl border bg-card p-5">
      <h2 id="categories-heading" class="text-lg font-semibold">App 分类执行统计</h2>
      <p class="mt-1 text-sm text-muted-foreground">
        按应用当前分类汇总所选时间范围内的 SQL 请求状态。
      </p>
      <table
        v-if="data.categories?.length"
        class="mt-4 w-full min-w-[680px] border-collapse text-sm"
      >
        <caption class="sr-only">
          按 App 分类汇总的 SQL 请求状态
        </caption>
        <thead class="text-muted-foreground">
          <tr class="border-b">
            <th scope="col" class="py-2 text-left font-medium">分类</th>
            <th scope="col" class="px-2 py-2 text-right font-medium">总请求</th>
            <th scope="col" class="px-2 py-2 text-right font-medium">成功</th>
            <th scope="col" class="px-2 py-2 text-right font-medium">失败</th>
            <th scope="col" class="px-2 py-2 text-right font-medium">拒绝</th>
            <th scope="col" class="px-2 py-2 text-right font-medium">执行中</th>
            <th scope="col" class="px-2 py-2 text-right font-medium">超时</th>
            <th scope="col" class="px-2 py-2 text-right font-medium">取消</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in data.categories" :key="item.category" class="border-b last:border-0">
            <th scope="row" class="py-2 text-left font-medium">
              <RouterLink class="console-link" :to="drill({ app_category: item.category })">{{
                item.category
              }}</RouterLink>
            </th>
            <td class="px-2 py-2 text-right font-medium tabular-nums">
              {{ number.format(item.total) }}
            </td>
            <td class="px-2 py-2 text-right tabular-nums">{{ number.format(item.succeeded) }}</td>
            <td class="px-2 py-2 text-right tabular-nums">{{ number.format(item.failed) }}</td>
            <td class="px-2 py-2 text-right tabular-nums">{{ number.format(item.denied) }}</td>
            <td class="px-2 py-2 text-right tabular-nums">{{ number.format(item.executing) }}</td>
            <td class="px-2 py-2 text-right tabular-nums">{{ number.format(item.timed_out) }}</td>
            <td class="px-2 py-2 text-right tabular-nums">{{ number.format(item.cancelled) }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="mt-4 rounded-md border border-dashed p-5 text-sm text-muted-foreground">
        所选时间范围内没有 SQL 请求。
      </p>
    </section>

    <section aria-labelledby="objects-heading" class="rounded-xl border bg-card p-5">
      <h2 id="objects-heading" class="text-lg font-semibold">对象请求排行 · 已放行</h2>
      <p class="mt-1 text-sm text-muted-foreground">
        展示前 10 个表或视图。同一请求对每个对象只计一次，引用多个对象则分别计数。
      </p>
      <table v-if="data.objects.length" class="mt-4 w-full table-fixed border-collapse text-sm">
        <caption class="sr-only">
          已放行请求数最多的对象
        </caption>
        <thead class="text-muted-foreground">
          <tr class="border-b">
            <th scope="col" class="w-10 py-2 text-left font-medium">排名</th>
            <th scope="col" class="px-2 py-2 text-left font-medium">对象</th>
            <th scope="col" class="w-24 py-2 text-right font-medium">请求数</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="(item, index) in data.objects"
            :key="JSON.stringify([item.schema, item.object_name])"
            class="border-b last:border-0"
          >
            <td class="py-2 tabular-nums">{{ index + 1 }}</td>
            <th scope="row" class="break-all px-2 py-2 text-left font-mono font-normal">
              <RouterLink
                class="console-link"
                :to="
                  drill({ object_ref: item.schema + '.' + item.object_name, status: 'admitted' })
                "
                >{{ item.schema }}.{{ item.object_name }}</RouterLink
              >
            </th>
            <td class="py-2 text-right font-medium tabular-nums">
              {{ number.format(item.request_count) }}
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="mt-4 rounded-md border border-dashed p-5 text-sm text-muted-foreground">
        所选时间范围内没有可归属到对象的已放行请求。
      </p>
    </section>
  </div>
</template>
