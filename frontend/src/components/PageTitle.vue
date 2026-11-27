<script setup lang="ts">
defineProps<{ eyebrow: string; title: string; description: string }>()
</script>

<template>
  <section class="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
    <div class="min-w-0 space-y-1.5">
      <p class="eyebrow"><span aria-hidden="true"></span>{{ eyebrow }}</p>
      <h1 class="text-3xl font-bold tracking-tight sm:text-4xl">{{ title }}</h1>
      <p class="max-w-3xl text-sm leading-relaxed text-muted-foreground">{{ description }}</p>
    </div>
    <div v-if="$slots.actions" class="flex shrink-0 flex-wrap items-center gap-2">
      <slot name="actions" />
    </div>
  </section>
</template>
