<script setup lang="ts">
defineProps<{ eyebrow: string; title: string; description: string }>()
</script>

<template>
  <section class="console-page-title">
    <div class="min-w-0">
      <slot name="back" />
      <div class="flex flex-wrap items-center gap-3">
        <h1 class="text-[22px] font-bold tracking-[-.5px] min-[851px]:text-[25px]">{{ title }}</h1>
        <slot name="badge" />
      </div>
      <p class="mt-1 max-w-3xl text-[13px] text-[#6b7a91]">{{ description }}</p>
    </div>
    <div v-if="$slots.actions" class="flex shrink-0 flex-wrap items-center gap-2">
      <slot name="actions" />
    </div>
  </section>
</template>
