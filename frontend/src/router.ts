import { watch } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import { AdminApiError, isAuthError } from '@/lib/api'
import { may, session } from '@/lib/session'
import { startupError } from './router-state'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'login', component: () => import('@/pages/LoginPage.vue') },
    {
      path: '/',
      component: () => import('@/pages/AdminShell.vue'),
      children: [
        { path: '', name: 'dashboard', component: () => import('@/pages/DashboardPage.vue') },
        {
          path: 'sql-analytics',
          name: 'sql-analytics',
          component: () => import('@/pages/DashboardPage.vue'),
          props: { analytics: true },
        },
        {
          path: 'permission-history',
          name: 'permission-history',
          component: () => import('@/pages/AuditPage.vue'),
        },
        { path: 'sql-test', name: 'sql-test', component: () => import('@/pages/SqlTestPage.vue') },
        {
          path: 'sql-requests',
          name: 'sql-requests',
          component: () => import('@/pages/SqlRequestsPage.vue'),
        },
        {
          path: 'audit-events',
          name: 'audit-events',
          component: () => import('@/pages/AuditPage.vue'),
        },
        {
          path: 'permissions',
          name: 'permissions',
          component: () => import('@/pages/PermissionsPage.vue'),
        },
        {
          path: 'approvals',
          name: 'approvals',
          component: () => import('@/pages/ApprovalsPage.vue'),
        },
        { path: 'groups', redirect: { name: 'feishu-subjects' } },
        {
          path: 'feishu-subjects',
          name: 'feishu-subjects',
          component: () => import('@/pages/FeishuSubjectsPage.vue'),
        },
        { path: 'objects', name: 'objects', component: () => import('@/pages/ObjectsPage.vue') },
        {
          path: 'catalog-settings',
          name: 'catalog-settings',
          component: () => import('@/pages/CatalogSettingsPage.vue'),
        },
        {
          path: 'administrators',
          name: 'administrators',
          component: () => import('@/pages/AdministratorsPage.vue'),
        },
        {
          path: 'gateway-apps',
          name: 'gateway-apps',
          component: () => import('@/pages/GatewayAppsPage.vue'),
        },
        {
          path: 'app-categories',
          name: 'app-categories',
          component: () => import('@/pages/AppCategoriesPage.vue'),
        },
        {
          path: 'execution-tokens',
          name: 'execution-tokens',
          redirect: (to) => ({
            name: 'gateway-apps',
            query: { ...to.query, legacy_tokens: '1' },
            hash: '#app-tokens',
          }),
        },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: { name: 'dashboard' } },
  ],
  scrollBehavior: (to, _from, saved) =>
    saved ?? (to.hash === '#app-tokens' ? { el: to.hash, top: 80 } : { top: 0 }),
})

let redirectingToLogin = false
router.beforeEach(async (to, from) => {
  if (to.name === 'login' && !session.identity.value && (redirectingToLogin || from.name)) {
    redirectingToLogin = false
    return true
  }
  if (from.name !== to.name || !session.identity.value) {
    startupError.value = null
    try {
      await session.refresh()
    } catch (error) {
      if (
        !isAuthError(error) &&
        !(error instanceof AdminApiError && error.status === 403) &&
        !(error instanceof DOMException && error.name === 'AbortError')
      ) {
        startupError.value = error
      }
    }
  }
  if (to.name === 'login') return session.identity.value ? { name: 'dashboard' } : true
  if (session.identity.value) {
    if (to.name === 'sql-test' && !may('useSqlTestConsole')) return { name: 'sql-requests' }
    if (to.name === 'catalog-settings' && !may('manageCatalogSettings')) return { name: 'objects' }
    if (to.name === 'app-categories' && !may('manageAppCategories')) return { name: 'gateway-apps' }
    return true
  }
  redirectingToLogin = true
  return { name: 'login', replace: true }
})

watch(session.identity, (active, previous) => {
  if (!active && previous && router.currentRoute.value.name !== 'login') {
    void router.replace({ name: 'login' })
  }
})
