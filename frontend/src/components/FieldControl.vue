<script setup lang="ts">
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'

const props = withDefaults(
  defineProps<{
    name: string
    label: string
    type?: string
    multiline?: boolean
    required?: boolean
    autocomplete?: string
    placeholder?: string
    hint?: string
    error?: string
    maxlength?: number
  }>(),
  { type: 'text' },
)
const value = defineModel<string>({ default: '' })
const update = (valueIn: string | number) => (value.value = String(valueIn))
const describedBy = () =>
  [props.hint && `${props.name}-hint`, props.error && `${props.name}-error`]
    .filter(Boolean)
    .join(' ') || undefined
</script>

<template>
  <div class="grid min-w-0 gap-2">
    <Label :for="name"
      >{{ label }} <span v-if="required" class="text-destructive" aria-hidden="true">*</span></Label
    >
    <slot :id="name" :invalid="!!error" :described-by="describedBy()">
      <Textarea
        v-if="multiline"
        :id="name"
        :model-value="value"
        :placeholder="placeholder"
        :required="required"
        :aria-invalid="!!error"
        :aria-describedby="describedBy()"
        :maxlength="maxlength"
        @update:model-value="update"
      />
      <Input
        v-else
        :id="name"
        :model-value="value"
        :type="type"
        :placeholder="placeholder"
        :required="required"
        :inputmode="type === 'number' ? 'numeric' : undefined"
        :autocomplete="autocomplete"
        :aria-invalid="!!error"
        :aria-describedby="describedBy()"
        :maxlength="maxlength"
        @update:model-value="update"
      />
    </slot>
    <p v-if="hint" :id="`${name}-hint`" class="text-xs text-muted-foreground">{{ hint }}</p>
    <p v-if="error" :id="`${name}-error`" class="text-xs text-destructive" role="alert">
      {{ error }}
    </p>
  </div>
</template>
