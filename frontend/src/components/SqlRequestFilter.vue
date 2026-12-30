<script setup lang="ts">
import { ref, watch } from 'vue'
import { Search, X } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { GatewayApp } from '@/lib/contracts'
import { requestIdPattern } from '@/lib/validation'
import type { SqlRequestFilters } from '@/lib/use-sql-request-filter'

defineProps<{ applications: readonly GatewayApp[] }>()
const model = defineModel<SqlRequestFilters>({ required: true })
const requestId = ref(model.value.request_id)
const appId = ref(model.value.app_id)
const chatType = ref(model.value.chat_type)
const errorCode = ref(model.value.error_code)
const error = ref('')

watch(model, (value) => {
  requestId.value = value.request_id
  appId.value = value.app_id
  chatType.value = value.chat_type
  errorCode.value = value.error_code
  error.value = ''
})

function apply() {
  const nextRequestId = requestId.value.trim().toLowerCase()
  if (nextRequestId && !requestIdPattern.test(nextRequestId)) {
    error.value = '请输入完整的 32 位十六进制请求 ID。'
    return
  }
  error.value = ''
  model.value = {
    request_id: nextRequestId,
    app_id: appId.value.trim(),
    chat_type: chatType.value,
    error_code: errorCode.value.trim(),
  }
}

function clear() {
  requestId.value = ''
  appId.value = ''
  chatType.value = ''
  errorCode.value = ''
  model.value = { request_id: '', app_id: '', chat_type: '', error_code: '' }
  error.value = ''
}
</script>

<template>
  <div class="space-y-2 rounded-xl border bg-card p-4 shadow-xs">
    <form
      class="grid gap-3 sm:grid-cols-2 lg:grid-cols-[minmax(12rem,1.2fr)_minmax(12rem,1fr)_minmax(10rem,0.8fr)_minmax(12rem,1fr)_auto] lg:items-end"
      role="search"
      aria-label="SQL 执行记录筛选"
      @submit.prevent="apply"
    >
      <div class="grid min-w-0 gap-2">
        <Label for="sql-request-id-filter">请求 ID</Label>
        <Input
          id="sql-request-id-filter"
          v-model="requestId"
          placeholder="完整请求 ID"
          autocomplete="off"
          :aria-invalid="!!error"
          :aria-describedby="error ? 'sql-request-filter-error' : undefined"
        />
      </div>
      <div class="grid min-w-0 gap-2">
        <Label for="sql-app-filter">应用</Label>
        <select
          id="sql-app-filter"
          v-model="appId"
          class="h-9 rounded-md border bg-background px-3 text-sm"
        >
          <option value="">全部应用</option>
          <option
            v-for="application in applications"
            :key="application.app_id"
            :value="application.app_id"
          >
            {{ application.display_name }}
          </option>
        </select>
      </div>
      <div class="grid min-w-0 gap-2">
        <Label for="sql-chat-type-filter">会话类型</Label>
        <select
          id="sql-chat-type-filter"
          v-model="chatType"
          class="h-9 rounded-md border bg-background px-3 text-sm"
        >
          <option value="">全部会话类型</option>
          <option value="group">群聊</option>
          <option value="p2p">私聊</option>
        </select>
      </div>
      <div class="grid min-w-0 gap-2">
        <Label for="sql-error-code-filter">错误码</Label>
        <Input
          id="sql-error-code-filter"
          v-model="errorCode"
          placeholder="完整错误码"
          autocomplete="off"
          maxlength="128"
        />
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="outline"><Search aria-hidden="true" />筛选</Button>
        <Button
          v-if="requestId || appId || chatType || errorCode || Object.values(model).some(Boolean)"
          type="button"
          variant="ghost"
          @click="clear"
          ><X aria-hidden="true" />清除</Button
        >
      </div>
    </form>
    <p v-if="error" id="sql-request-filter-error" role="alert" class="text-xs text-destructive">
      {{ error }}
    </p>
  </div>
</template>
