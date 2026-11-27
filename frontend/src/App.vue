<script setup lang="ts">
import { LoaderCircle } from '@lucide/vue'
import { RouterView } from 'vue-router'
</script>

<template>
  <RouterView v-if="$route.matched.length" />
  <div
    v-else
    role="status"
    class="flex min-h-svh items-center justify-center gap-2 text-sm text-muted-foreground"
  >
    <LoaderCircle class="size-4 animate-spin" aria-hidden="true" />正在检查管理会话…
  </div>
</template>
