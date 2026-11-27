<script setup lang="ts">
import { LoaderCircle } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import ErrorNotice from './ErrorNotice.vue'

defineProps<{ loading: boolean; error: unknown }>()
const emit = defineEmits<{ retry: [] }>()
</script>

<template>
  <p v-if="loading" role="status" class="flex items-center gap-2 text-sm text-muted-foreground">
    <LoaderCircle class="size-4 animate-spin" aria-hidden="true" />正在加载记录详情…
  </p>
  <div v-else-if="error" class="space-y-2">
    <ErrorNotice :error="error" title="无法加载记录详情" />
    <Button variant="outline" size="sm" @click="emit('retry')">重试</Button>
  </div>
</template>
