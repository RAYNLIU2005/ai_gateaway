<script setup lang="ts">
import { nextTick, onScopeDispose, reactive, ref, shallowRef } from 'vue'
import { Layers, LoaderCircle } from '@lucide/vue'
import { useRouter } from 'vue-router'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import ErrorNotice from '@/components/ErrorNotice.vue'
import FieldControl from '@/components/FieldControl.vue'
import { session } from '@/lib/session'
import { limits, requiredFields } from '@/lib/validation'
import { startupError } from '@/router-state'

const router = useRouter()
const fields = reactive({ username: '', password: '' })
const errors = ref<Record<string, string>>({})
const failure = shallowRef<unknown>(null)
const busy = ref(false)
const form = ref<HTMLFormElement>()
const abort = new AbortController()

function clearPassword() {
  fields.password = ''
}
window.addEventListener('pagehide', clearPassword)
onScopeDispose(() => {
  abort.abort()
  clearPassword()
  window.removeEventListener('pagehide', clearPassword)
})

async function login() {
  if (busy.value) return
  errors.value = requiredFields({ username: [fields.username, 'LDAP 账号', limits.username] })
  if (!fields.password) errors.value.password = '请填写密码。'
  else if ([...fields.password].length > limits.password)
    errors.value.password = `密码不能超过 ${limits.password} 个字符。`
  if (Object.keys(errors.value).length) {
    await nextTick()
    form.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
    return
  }
  busy.value = true
  startupError.value = null
  failure.value = null
  const input = { username: fields.username.trim(), password: fields.password }
  clearPassword()
  try {
    await session.login(input, abort.signal)
    if (!abort.signal.aborted) await router.replace({ name: 'dashboard' })
  } catch (error) {
    if (!abort.signal.aborted) failure.value = error
  } finally {
    input.password = ''
    busy.value = false
  }
}
</script>

<template>
  <main class="login-background grid min-h-svh place-items-center px-4 py-10">
    <Card class="console-login-card">
      <div class="mb-6 flex items-center gap-[11px] text-[21px] font-bold tracking-[-.6px]">
        <span class="brand-icon"><Layers class="size-5" aria-hidden="true" /></span>Gateway
      </div>
      <h1 class="text-[25px] font-bold tracking-[-.5px]">管理员登录</h1>
      <p class="mt-1 text-[13px] text-muted-foreground">使用已开通后台权限的企业目录账号。</p>
      <form ref="form" novalidate class="mt-4 space-y-4" @submit.prevent="login">
        <ErrorNotice
          :error="failure || startupError"
          :title="failure ? '登录失败' : '无法校验当前会话'"
        />
        <fieldset :disabled="busy" class="grid gap-3">
          <FieldControl
            v-model="fields.username"
            name="login-username"
            label="LDAP 账号"
            autocomplete="username"
            :error="errors.username"
            required
          />
          <FieldControl
            v-model="fields.password"
            name="login-password"
            label="密码"
            type="password"
            autocomplete="current-password"
            :error="errors.password"
            required
          />
          <p class="console-note">仅限授权管理员访问。账号由 OpenLDAP 验证。</p>
          <Button class="w-full" type="submit"
            ><LoaderCircle v-if="busy" class="animate-spin" aria-hidden="true" />{{
              busy ? '正在验证…' : '进入控制台'
            }}</Button
          >
        </fieldset>
      </form>
      <a class="block text-center text-sm text-blue-700" href="/api/me/login">企业个人工作台 →</a>
    </Card>
  </main>
</template>
