<script setup lang="ts">
import { RouterLink, type RouteLocationRaw } from 'vue-router'

defineProps<{ to?: RouteLocationRaw; text: string }>()
</script>

<template>
  <RouterLink v-if="to" :to="to" class="text-primary underline underline-offset-4">{{
    text
  }}</RouterLink>
  <template v-else>{{ text }}</template>
</template>
