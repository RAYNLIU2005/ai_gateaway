<script setup lang="ts">
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import type { RegexGrantRule } from '@/lib/contracts'
import { displayTime, oaStatusLabel, regexRuleStatus } from '@/lib/display'

defineProps<{ rules: RegexGrantRule[] }>()
defineSlots<{ actions(props: { rule: RegexGrantRule }): unknown }>()
</script>

<template>
  <div class="min-w-0 rounded-lg border">
    <Table>
      <TableHeader class="bg-muted/50">
        <TableRow>
          <TableHead scope="col">Schema</TableHead>
          <TableHead scope="col">规则范围</TableHead>
          <TableHead scope="col">正则表达式</TableHead>
          <TableHead scope="col">版本</TableHead>
          <TableHead scope="col">状态</TableHead>
          <TableHead scope="col">最近对账</TableHead>
          <TableHead scope="col">操作</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        <TableRow v-for="rule in rules" :key="rule.id">
          <TableCell class="font-medium">{{ rule.schema }}</TableCell>
          <TableCell>{{ rule.app_id ?? '主体级' }}</TableCell>
          <TableCell class="min-w-32 max-w-56 whitespace-normal break-all">
            <code v-if="rule.active_pattern">{{ rule.active_pattern }}</code>
            <p
              v-if="
                rule.requested_pattern &&
                (!rule.active_pattern || rule.oa_status === 'pending' || rule.approved_pattern)
              "
              class="text-muted-foreground"
            >
              申请：<code>{{ rule.requested_pattern }}</code>
            </p>
            <p
              v-else-if="!rule.active_pattern && rule.approved_pattern"
              class="text-muted-foreground"
            >
              待同步：<code>{{ rule.approved_pattern }}</code>
            </p>
            <span v-if="!rule.active_pattern && !rule.requested_pattern && !rule.approved_pattern"
              >—</span
            >
          </TableCell>
          <TableCell>{{ rule.active_generation ?? '—' }}</TableCell>
          <TableCell class="min-w-28 whitespace-normal">
            <span class="rounded-md bg-muted px-2 py-0.5">{{ regexRuleStatus(rule) }}</span>
            <p v-if="rule.oa_error" class="mt-1 break-all text-destructive">
              审批同步异常：{{ rule.oa_error }}
            </p>
          </TableCell>
          <TableCell class="text-muted-foreground">
            <p>{{ displayTime(rule.last_sync_at) }}</p>
            <p>{{ oaStatusLabel(rule.oa_status) }}</p>
            <p v-if="rule.last_sync_error" class="max-w-48 whitespace-normal text-destructive">
              授权对账失败，未写入部分权限。请检查管理库与审计状态，后台会重试。
            </p>
          </TableCell>
          <TableCell>
            <div class="flex flex-wrap gap-1">
              <slot name="actions" :rule="rule" />
            </div>
          </TableCell>
        </TableRow>
      </TableBody>
    </Table>
  </div>
</template>
