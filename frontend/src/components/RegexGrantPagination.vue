<script setup lang="ts">
import { Button } from '@/components/ui/button'
import type { Page } from '@/lib/contracts'

defineProps<{ page: Page<unknown>; disabled: boolean }>()
const emit = defineEmits<{ page: [offset: number] }>()
</script>

<template>
  <div class="flex flex-wrap items-center justify-between gap-2 text-sm text-muted-foreground">
    <span>共 {{ page.total }} 项</span>
    <div v-if="page.total > page.limit || page.offset" class="flex gap-2">
      <Button
        size="sm"
        variant="outline"
        type="button"
        :disabled="disabled || !page.offset"
        @click="emit('page', Math.max(0, page.offset - page.limit))"
        >上一页</Button
      >
      <Button
        size="sm"
        variant="outline"
        type="button"
        :disabled="disabled || page.offset + page.limit >= page.total"
        @click="emit('page', page.offset + page.limit)"
        >下一页</Button
      >
    </div>
  </div>
</template>
