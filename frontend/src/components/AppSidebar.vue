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
  <Sidebar collapsible="offcanvas">
    <SidebarHeader class="px-[14px] pt-[21px] pb-0">
      <RouterLink
        :to="{ name: 'dashboard' }"
        class="flex items-center gap-[11px] rounded-lg px-[9px] text-[21px] font-bold tracking-[-.6px] text-white"
        @click="setOpenMobile(false)"
      >
        <span class="brand-icon"><Database class="size-5" aria-hidden="true" /></span>
        <span class="min-w-0"> Gateway </span>
      </RouterLink>
    </SidebarHeader>
    <SidebarContent>
      <nav aria-label="管理后台导航">
        <SidebarGroup
          v-for="section in visibleNavigation"
          :key="section.label"
          class="px-[14px] py-0"
        >
          <SidebarGroupLabel
            class="mt-[17px] mb-[6px] h-auto px-[14px] text-[11px] tracking-[1.4px] text-[#91a7c1]"
            >{{ section.label }}</SidebarGroupLabel
          >
          <SidebarMenu class="gap-0.5">
            <SidebarMenuItem v-for="link in section.links" :key="link.name">
              <SidebarMenuButton
                as-child
                :is-active="
                  link.name === route.name ||
                  (route.name === 'app-categories' && link.name === 'gateway-apps')
                "
                class="h-[42px] gap-3 rounded-lg px-[14px] text-sm"
              >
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
      <div class="rounded-xl border border-blue-100/15 bg-white/5 p-3 text-blue-50">
        <p class="flex items-center gap-2 text-xs font-semibold">
          <ShieldCheck class="size-4 text-blue-200" aria-hidden="true" />只读执行网关
        </p>
        <p class="mt-1 text-xs leading-relaxed text-blue-100/70">
          SQL 由可信 Agent 提交，后台可核对运行记录。
        </p>
      </div>
    </SidebarFooter>
  </Sidebar>
</template>
