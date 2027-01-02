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
    <SheetContent
      class="w-full overflow-y-auto"
      :class="wide ? 'sm:max-w-[590px]' : 'sm:max-w-[530px]'"
    >
      <SheetHeader class="px-6 pt-6 pr-12"
        ><SheetTitle>{{ title }}</SheetTitle
        ><SheetDescription>{{ description }}</SheetDescription></SheetHeader
      >
      <div class="grid min-w-0 gap-5 px-4 pb-6 sm:px-6">
        <slot />
        <dl v-if="fields?.length" class="grid gap-3">
          <div
            v-for="field in fields"
            :key="field.label"
            class="grid grid-cols-[minmax(80px,108px)_minmax(0,1fr)] gap-3 text-[13px]"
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
