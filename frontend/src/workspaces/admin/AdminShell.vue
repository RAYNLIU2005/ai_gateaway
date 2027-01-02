<script setup lang="ts">
import { computed, ref, shallowRef } from 'vue'
import { LogOut } from '@lucide/vue'
import { RouterView, useRoute, useRouter } from 'vue-router'
import { Button } from '@/components/ui/button'
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar'
import AppSidebar from '@/workspaces/admin/AppSidebar.vue'
import ErrorNotice from '@/components/ErrorNotice.vue'
import { roleLabels } from '@/lib/access'
import { navigation } from '@/lib/navigation'
import { session } from '@/lib/session'

const route = useRoute()
const router = useRouter()
const { identity } = session
const scope = computed(() =>
  JSON.stringify(identity.value && [identity.value.id, identity.value.role]),
)
const section = computed(() =>
  navigation.find((group) => group.links.some((link) => link.name === route.name)),
)
const page = computed(() => section.value?.links.find((link) => link.name === route.name)?.label)
const busy = ref(false)
const error = shallowRef<unknown>(null)

async function logout() {
  if (busy.value) return
  busy.value = true
  error.value = null
  try {
    await session.logout()
    await router.replace({ name: 'login' })
  } catch (failure) {
    error.value = failure
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <SidebarProvider v-if="identity" class="console-shell min-w-0" style="--sidebar-width: 218px">
    <AppSidebar />
    <SidebarInset class="min-w-0 bg-transparent">
      <header
        class="console-topbar flex flex-wrap items-center justify-between gap-2 border-b bg-card text-[13px]"
      >
        <div class="flex min-w-0 items-center gap-2 text-sm text-muted-foreground sm:gap-3">
          <SidebarTrigger class="min-[851px]:hidden" title="切换导航" aria-label="切换导航" />
          <span class="hidden min-[851px]:inline">{{ section?.label || '应用接入' }}</span><span
            aria-hidden="true"
            class="hidden min-[851px]:inline"
            >/</span
          >
          <span class="truncate font-medium text-foreground">{{
            page || (route.name === 'app-categories' ? '应用分类' : '管理控制台')
          }}</span>
        </div>
        <div class="flex min-w-0 items-center gap-2 sm:gap-3">
          <span class="console-avatar" aria-hidden="true">{{
            Array.from(identity.username)[0]
          }}</span>
          <div class="min-w-0 text-right text-xs leading-tight">
            <span
              class="block max-w-28 truncate font-medium sm:max-w-44"
              :title="identity.username"
              >{{ identity.username }}</span
            >
            <span class="text-xs text-muted-foreground">{{ roleLabels[identity.role] }}</span>
          </div>
          <Button variant="ghost" size="sm" :disabled="busy" @click="logout">
            <LogOut aria-hidden="true" />退出
          </Button>
        </div>
      </header>
      <div id="main-content" class="console-page mx-auto w-full min-w-0 max-w-[1680px]">
        <ErrorNotice :error="error" title="无法退出登录" />
        <RouterView :key="scope" />
      </div>
    </SidebarInset>
  </SidebarProvider>
</template>
