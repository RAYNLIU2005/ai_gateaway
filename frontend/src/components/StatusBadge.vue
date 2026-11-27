<script setup lang="ts">
import { computed } from 'vue'
import { Badge } from '@/components/ui/badge'
import { statusLabel } from '@/lib/display'

const props = defineProps<{ value: string }>()
const tone = computed(() => {
  if (['approved', 'success', 'succeeded', 'enabled', 'active'].includes(props.value)) return 'good'
  if (
    [
      'pending',
      'running',
      'executing',
      'timeout',
      'timed_out',
      'unknown',
      'pending_reconciliation',
      'reconciliation_required',
    ].includes(props.value)
  )
    return 'warning'
  if (['rejected', 'denied', 'error', 'failed', 'revoked'].includes(props.value)) return 'bad'
  return 'neutral'
})
</script>

<template>
  <Badge variant="outline" class="status-badge" :data-tone="tone">
    <span class="size-1.5 rounded-full bg-current" aria-hidden="true"></span
    >{{ statusLabel(value) }}
  </Badge>
</template>
