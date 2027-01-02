<script setup lang="ts">
import { onMounted, onScopeDispose, reactive, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import ErrorNotice from '@/components/ErrorNotice.vue'
import FieldControl from '@/components/FieldControl.vue'
import PageTitle from '@/components/PageTitle.vue'
import { Button } from '@/components/ui/button'
import { adminApi } from '@/lib/api'
import { parseSchemaRules } from '@/features/settings/catalog-settings'
import type { CatalogSettings } from '@/lib/contracts'
import { displayTime } from '@/lib/display'
import { may, session } from '@/lib/session'

const controller = new AbortController()
const { signal } = controller
const loading = ref(false)
const saving = ref(false)
const loaded = ref(false)
const fault = shallowRef<unknown>(null)
const message = ref('')
const updatedAt = ref<string | null>(null)
const draft = reactive({ schemas: '', prefixes: '' })
const errors = reactive({ schemas: '', prefixes: '' })

function populate(settings: CatalogSettings) {
  updatedAt.value = settings.updated_at
  draft.schemas = settings.excluded_schemas.join('\n')
  draft.prefixes = settings.excluded_prefixes.join('\n')
}

async function load() {
  if (!may('manageCatalogSettings') || loading.value) return
  loading.value = true
  fault.value = null
  try {
    const result = await session.read(() => adminApi.catalogSettings(signal), signal)
    populate(result)
    loaded.value = true
  } catch (error) {
    if (!signal.aborted) fault.value = error
  } finally {
    loading.value = false
  }
}

async function save() {
  if (!loaded.value || saving.value) return
  fault.value = null
  message.value = ''
  const schemas = parseSchemaRules(draft.schemas)
  const prefixes = parseSchemaRules(draft.prefixes)
  errors.schemas = 'error' in schemas ? schemas.error : ''
  errors.prefixes = 'error' in prefixes ? prefixes.error : ''
  if (!('values' in schemas) || !('values' in prefixes)) return
  const payload = { excluded_schemas: schemas.values, excluded_prefixes: prefixes.values }
  saving.value = true
  try {
    const result = await session.change(
      (csrf) => adminApi.updateCatalogSettings(payload, csrf, signal),
      signal,
      'manageCatalogSettings',
    )
    populate(result)
    message.value = '规则已保存，排除项已从对象目录隐藏。后台将按新规则同步。'
  } catch (error) {
    if (!signal.aborted) fault.value = error
  } finally {
    saving.value = false
  }
}

const options = shallowRef<Record<string, unknown>>({})
const optionPatch = ref('{}')
const optionsError = shallowRef<unknown>()
const optionsReady = ref(false)
const optionNotice = ref('')
async function loadOptions() {
  if (!may('manageCatalogSettings')) return
  optionsError.value = null
  try {
    options.value = (await session.read(() => adminApi.globalSettings(signal), signal)).options
    optionsReady.value = true
  } catch (error) {
    if (!signal.aborted) optionsError.value = error
  }
}
async function saveOptions() {
  if (saving.value || !optionsReady.value) return
  optionNotice.value = ''
  optionsError.value = null
  let patch
  try {
    patch = JSON.parse(optionPatch.value)
    if (!patch || typeof patch !== 'object' || Array.isArray(patch) || !Object.keys(patch).length)
      throw new Error()
  } catch {
    optionNotice.value = '请填写至少一个键值对，格式为 JSON 对象。'
    return
  }
  saving.value = true
  try {
    options.value = (
      await session.change(
        (csrf) => adminApi.patchOptions(patch, csrf, signal),
        signal,
        'manageCatalogSettings',
      )
    ).options
    optionPatch.value = '{}'
    optionNotice.value = '扩展配置已保存。'
  } catch (error) {
    if (!signal.aborted) optionsError.value = error
  } finally {
    saving.value = false
  }
}
const tab = ref<'catalog' | 'extensions'>('catalog')
onMounted(loadOptions)
onMounted(load)
onScopeDispose(() => controller.abort())
</script>

<template>
  <PageTitle
    eyebrow="系统设置"
    title="全局设置"
    description="排除无需在对象目录展示的 Schema。规则会应用于目录和后台扫描；成功同步后撤回仅由正则规则支撑的授权，保留对象登记和人工授权。"
  >
    <template #actions>
      <Button as-child variant="outline"
        ><RouterLink :to="{ name: 'objects' }">对象目录</RouterLink></Button
      >
    </template>
  </PageTitle>
  <nav class="console-tabs" aria-label="设置分类">
    <Button
      :variant="tab === 'catalog' ? 'default' : 'ghost'"
      :aria-pressed="tab === 'catalog'"
      @click="tab = 'catalog'"
      >对象目录</Button
    >
    <Button
      :variant="tab === 'extensions' ? 'default' : 'ghost'"
      :aria-pressed="tab === 'extensions'"
      @click="tab = 'extensions'"
      >扩展配置</Button
    >
  </nav>
  <section
    v-show="tab === 'catalog'"
    class="data-panel max-w-3xl space-y-4 p-4 sm:p-6"
    aria-label="Schema 排除规则"
    :aria-busy="loading || saving"
  >
    <p v-if="loading" role="status" class="text-sm text-muted-foreground">正在加载配置…</p>
    <ErrorNotice :error="fault" :title="loaded ? '无法保存配置' : '无法加载配置'" />
    <Button v-if="!loaded && fault" type="button" variant="outline" @click="load">重试</Button>
    <p v-if="loaded" class="text-sm text-muted-foreground">
      更新时间：{{ displayTime(updatedAt) }}
    </p>
    <form v-if="loaded" @submit.prevent="save">
      <fieldset :disabled="saving" class="space-y-5">
        <legend class="mb-3 font-semibold">Schema 排除规则</legend>
        <p class="text-sm text-muted-foreground">
          每行填写一条，区分大小写，按原文匹配。留空表示不使用这类规则；系统 Schema 始终不会被扫描。
        </p>
        <FieldControl
          v-model="draft.schemas"
          name="excluded-schemas"
          label="按名称排除"
          hint="只排除完整名称匹配的 Schema，例如 public、staging。"
          :error="errors.schemas"
          multiline
        />
        <FieldControl
          v-model="draft.prefixes"
          name="excluded-prefixes"
          label="按前缀排除"
          hint="例如 dev_ 会排除 dev_sales，但不会排除 devops。下划线不是通配符。"
          :error="errors.prefixes"
          multiline
        />
        <Button type="submit">{{ saving ? '正在保存…' : '保存排除规则' }}</Button>
      </fieldset>
    </form>
    <p v-if="message" role="status" class="text-sm text-muted-foreground">{{ message }}</p>
  </section>
  <section v-show="tab === 'extensions'" class="data-panel max-w-3xl space-y-4 p-4 sm:p-6">
    <h2 class="font-semibold">扩展配置</h2>
    <ErrorNotice :error="optionsError" title="扩展配置操作失败" />
    <Button v-if="!optionsReady && optionsError" @click="loadOptions">重试</Button>
    <form v-if="optionsReady" class="space-y-4" @submit.prevent="saveOptions">
      <pre class="max-h-64 overflow-auto rounded-md bg-muted p-3 text-sm">{{
        JSON.stringify(options, null, 2)
      }}</pre>
      <FieldControl
        v-model="optionPatch"
        multiline
        name="options"
        label="本次变更（JSON）"
        hint="只填写要修改的键，值为 null 时删除。键名以小写字母开头，支持数字、点、连字符和下划线。禁止填写凭据。"
      />
      <Button type="submit" :disabled="saving">保存扩展配置</Button>
      <p v-if="optionNotice" role="status">{{ optionNotice }}</p>
    </form>
  </section>
</template>
