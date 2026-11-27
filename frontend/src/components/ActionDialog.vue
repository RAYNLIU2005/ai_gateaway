<script setup lang="ts">
import { nextTick, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { LoaderCircle } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import ErrorNotice from './ErrorNotice.vue'

const props = defineProps<{
  title: string
  description: string
  submitLabel: string
  destructive?: boolean
  wide?: boolean
  submitDisabled?: boolean
  submit: (signal: AbortSignal) => Promise<boolean | void>
}>()
const emit = defineEmits<{ saved: [] }>()
const open = defineModel<boolean>('open', { required: true })
const form = ref<HTMLFormElement>()
const busy = ref(false)
const error = shallowRef<unknown>(null)
let controller: AbortController | undefined

function reset() {
  controller?.abort()
  controller = undefined
  busy.value = false
  error.value = null
}
watch(open, reset, { flush: 'sync' })
onScopeDispose(reset)

async function save() {
  if (busy.value || props.submitDisabled) return
  const pending = new AbortController()
  controller = pending
  busy.value = true
  error.value = null
  try {
    const valid = await props.submit(pending.signal)
    if (pending.signal.aborted) return
    if (valid === false) {
      await nextTick()
      form.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
      return
    }
    open.value = false
    emit('saved')
  } catch (failure) {
    if (!pending.signal.aborted) error.value = failure
  } finally {
    if (controller === pending) busy.value = false
  }
}
</script>

<template>
  <Dialog v-model:open="open">
    <DialogContent
      :class="[
        'max-h-[calc(100dvh-2rem)] overflow-y-auto',
        wide ? 'p-4 sm:max-w-[min(64rem,calc(100%-2rem))] sm:p-6' : 'sm:max-w-2xl',
      ]"
      :show-close-button="false"
    >
      <DialogHeader>
        <DialogTitle>{{ title }}</DialogTitle>
        <DialogDescription>{{ description }}</DialogDescription>
      </DialogHeader>
      <form ref="form" novalidate class="grid min-w-0 gap-4" @submit.prevent="save">
        <ErrorNotice :error="error" />
        <fieldset :disabled="busy" class="grid min-w-0 gap-4"><slot /></fieldset>
        <DialogFooter>
          <Button type="button" variant="outline" :disabled="busy" @click="open = false"
            >取消</Button
          >
          <Button
            type="submit"
            :variant="destructive ? 'destructive' : 'default'"
            :disabled="busy || submitDisabled"
          >
            <LoaderCircle v-if="busy" class="animate-spin" aria-hidden="true" />{{
              busy ? '正在提交…' : submitLabel
            }}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  </Dialog>
</template>
