<script setup lang="ts">
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import type { RouteLocationRaw } from 'vue-router'
import { show } from '@/lib/display'
import RecordLink from './RecordLink.vue'

defineProps<{
  title: string
  description: string
  wide?: boolean
  fields?: { label: string; value: unknown; to?: RouteLocationRaw }[]
}>()
const open = defineModel<boolean>('open', { required: true })
</script>

<template>
  <Sheet v-model:open="open">
    <SheetContent class="w-full overflow-y-auto" :class="wide ? 'sm:max-w-4xl' : 'sm:max-w-xl'">
      <SheetHeader class="border-b pr-12"
        ><SheetTitle>{{ title }}</SheetTitle
        ><SheetDescription>{{ description }}</SheetDescription></SheetHeader
      >
      <div class="grid min-w-0 gap-5 px-4 pb-6 sm:px-6">
        <slot />
        <dl v-if="fields?.length" class="divide-y rounded-lg border">
          <div
            v-for="field in fields"
            :key="field.label"
            class="grid gap-2 p-3 text-sm sm:grid-cols-[8rem_minmax(0,1fr)] sm:px-4"
          >
            <dt class="font-medium text-muted-foreground">{{ field.label }}</dt>
            <dd class="whitespace-pre-wrap break-all">
              <RecordLink :to="field.to" :text="show(field.value)" />
            </dd>
          </div>
        </dl>
        <slot name="actions" />
      </div>
    </SheetContent>
  </Sheet>
</template>
