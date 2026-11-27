<script setup lang="ts">
import { ref, watch } from 'vue'
import { Search, X } from '@lucide/vue'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { requestIdPattern } from '@/lib/validation'

const model = defineModel<string>({ required: true })
const value = ref(model.value)
const error = ref('')
watch(model, () => {
  value.value = model.value
  error.value = ''
})
function apply() {
  const id = value.value.trim().toLowerCase()
  if (id && !requestIdPattern.test(id)) {
    error.value = '请输入完整的 32 位十六进制请求 ID。'
    return
  }
  error.value = ''
  model.value = id
}
function clear() {
  value.value = ''
  model.value = ''
  error.value = ''
}
</script>

<template>
  <div class="space-y-2 rounded-xl border bg-card p-4 shadow-xs">
    <form class="flex flex-wrap items-end gap-2" @submit.prevent="apply">
      <div class="grid min-w-40 flex-1 gap-2 sm:max-w-md">
        <Label for="request-filter">请求 ID</Label>
        <Input
          id="request-filter"
          v-model="value"
          placeholder="输入完整请求 ID"
          autocomplete="off"
          :aria-invalid="!!error"
          :aria-describedby="error ? 'request-filter-error' : undefined"
        />
      </div>
      <Button type="submit" variant="outline"><Search aria-hidden="true" />筛选</Button>
      <Button v-if="model || value" type="button" variant="ghost" @click="clear"
        ><X aria-hidden="true" />清除</Button
      >
    </form>
    <p v-if="error" id="request-filter-error" role="alert" class="text-xs text-destructive">
      {{ error }}
    </p>
  </div>
</template>
