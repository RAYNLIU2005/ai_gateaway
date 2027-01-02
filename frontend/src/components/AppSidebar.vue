<script setup lang="ts">
import { Layers } from '@lucide/vue'
import { useRoute, RouterLink } from 'vue-router'
import { computed } from 'vue'
import {
  Sidebar,
  SidebarContent,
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
    <SidebarHeader class="px-[14px] pt-[21px] pb-3">
      <RouterLink
        :to="{ name: 'dashboard' }"
        class="flex items-center gap-[11px] rounded-lg px-[9px] text-[21px] font-bold tracking-[-.6px] text-white"
        @click="setOpenMobile(false)"
      >
        <span class="brand-icon"><Layers class="size-5" aria-hidden="true" /></span>
        <span class="min-w-0"> Gateway </span>
      </RouterLink>
    </SidebarHeader>
    <SidebarContent>
      <a class="px-7 py-2 text-sm text-white" href="/enterprise/">企业 MCP 与全渠道监控</a>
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
  </Sidebar>
</template>
