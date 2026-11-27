<script setup lang="ts">
import { Database, ShieldCheck } from '@lucide/vue'
import { useRoute, RouterLink } from 'vue-router'
import { computed } from 'vue'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from '@/components/ui/sidebar'
import { navigation } from '@/lib/navigation'
import { may } from '@/lib/session'

const route = useRoute()
const { setOpenMobile } = useSidebar()
const visibleNavigation = computed(() =>
  navigation.map((section) => ({
    ...section,
    links: section.links.filter((link) => !('ability' in link) || may(link.ability)),
  })),
)
</script>

<template>
  <Sidebar>
    <SidebarHeader class="px-4 pt-6 pb-4">
      <RouterLink
        :to="{ name: 'sql-requests' }"
        class="flex items-center gap-3 rounded-lg px-2 py-1"
        @click="setOpenMobile(false)"
      >
        <span class="brand-icon"><Database class="size-5" aria-hidden="true" /></span>
        <span class="min-w-0">
          <span class="block truncate font-semibold tracking-wide text-white">数据访问网关</span>
          <span class="block pt-0.5 text-xs text-teal-100/70">管理控制台</span>
        </span>
      </RouterLink>
    </SidebarHeader>
    <SidebarContent>
      <nav aria-label="管理后台导航">
        <SidebarGroup v-for="section in visibleNavigation" :key="section.label" class="px-4 py-2">
          <SidebarGroupLabel class="text-xs tracking-wider text-teal-100/70">{{
            section.label
          }}</SidebarGroupLabel>
          <SidebarMenu>
            <SidebarMenuItem v-for="link in section.links" :key="link.name">
              <SidebarMenuButton as-child :is-active="link.name === route.name" class="h-9 gap-2.5">
                <RouterLink :to="{ name: link.name }" @click="setOpenMobile(false)">
                  <component :is="link.icon" aria-hidden="true" />{{ link.label }}
                </RouterLink>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarGroup>
      </nav>
    </SidebarContent>
    <SidebarFooter class="p-4">
      <div class="rounded-xl border border-teal-100/15 bg-white/5 p-3 text-teal-50">
        <p class="flex items-center gap-2 text-xs font-semibold">
          <ShieldCheck class="size-4 text-teal-200" aria-hidden="true" />只读执行网关
        </p>
        <p class="mt-1 text-xs leading-relaxed text-teal-100/70">
          SQL 由可信 Agent 提交，后台可核对运行记录。
        </p>
      </div>
    </SidebarFooter>
  </Sidebar>
</template>
