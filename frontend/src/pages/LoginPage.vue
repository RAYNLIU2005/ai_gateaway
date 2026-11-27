<script setup lang="ts">
import { nextTick, onScopeDispose, reactive, ref, shallowRef } from 'vue'
import { Database, LoaderCircle, LockKeyhole, ShieldCheck } from '@lucide/vue'
import { useRouter } from 'vue-router'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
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
    if (!abort.signal.aborted) await router.replace({ name: 'sql-requests' })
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
    <div class="grid w-full max-w-4xl gap-8 lg:grid-cols-[1fr_24rem] lg:items-center lg:gap-12">
      <section class="space-y-4 px-1 text-teal-50 sm:px-0 text-center lg:text-left">
        <div class="brand-icon mx-auto lg:mx-0"><Database class="size-5" aria-hidden="true" /></div>
        <p class="text-xs font-semibold tracking-widest text-teal-200">管理控制台</p>
        <h1 class="text-4xl font-bold tracking-tight sm:text-5xl">数据访问网关</h1>
        <p class="text-sm leading-relaxed text-teal-100/80">
          集中管理只读数据访问授权、审批及执行审计。
        </p>
      </section>
      <Card class="border-white/20 shadow-2xl">
        <CardHeader>
          <CardTitle class="flex items-center gap-2 text-xl"
            ><LockKeyhole class="size-5 text-primary" aria-hidden="true" />管理员登录</CardTitle
          >
          <CardDescription>使用已开通后台权限的 OpenLDAP 账号。</CardDescription>
        </CardHeader>
        <CardContent>
          <form ref="form" novalidate class="space-y-4" @submit.prevent="login">
            <ErrorNotice
              :error="failure || startupError"
              :title="failure ? '登录失败' : '无法校验当前会话'"
            />
            <fieldset :disabled="busy" class="grid gap-4">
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
              <Button class="w-full" type="submit"
                ><LoaderCircle v-if="busy" class="animate-spin" aria-hidden="true" />{{
                  busy ? '正在验证…' : '登录'
                }}</Button
              >
            </fieldset>
          </form>
          <p class="mt-4 flex items-center justify-center gap-1.5 text-xs text-muted-foreground">
            <ShieldCheck class="size-3.5" aria-hidden="true" />仅限授权管理员访问
          </p>
        </CardContent>
      </Card>
    </div>
  </main>
</template>
