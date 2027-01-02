import { ref, type Ref } from 'vue'
import { routes } from './navigation'
export type Filters = Record<string, string>
export const oldRoutes = [
  '/',
  '/sql-requests',
  '/sql-analytics',
  '/feishu-subjects',
  '/objects',
  '/permissions',
  '/approvals',
  '/gateway-apps',
  '/sql-test',
  '/audit-events',
  '/permission-history',
  '/administrators',
  '/catalog-settings',
  '/app-categories',
]

export function useNavigation(
  personal: boolean,
  dialog: Ref<HTMLDialogElement | undefined>,
  isFrame: () => boolean,
) {
  const prefix = personal ? '' : '/enterprise'
  const here = () => new URL(location.href)
  const address = ref(here())
  const backStack = ref(Boolean(history.state?.enterprise))
  const localPath = () => address.value.pathname.replace(/^\/enterprise(?=\/|$)/, '') || '/'
  const routeIndex = () => {
    const path = localPath()
    if (path.startsWith('/enterprise-users/')) return 14
    return routes.indexOf(path)
  }
  function readState() {
    const q = address.value.searchParams
    const filters: Filters = {}
    for (const [key, value] of q)
      if (!['tab', 'page', 'q', 'days', 'record'].includes(key)) filters[key] = value
    return {
      tab: Number(q.get('tab')) || 0,
      page: Math.max(0, Number(q.get('page')) || 0),
      days: [1, 3, 7].includes(Number(q.get('days'))) ? Number(q.get('days')) : 7,
      query: q.get('q') || '',
      filters,
    }
  }
  function navigate(path: string, replace = false) {
    dialog.value?.close()
    document.body.classList.remove('open')
    history[replace ? 'replaceState' : 'pushState'](
      replace ? history.state : { enterprise: true },
      '',
      path,
    )
    address.value = here()
    backStack.value = Boolean(history.state?.enterprise)
    if (!replace) scrollTo(0, 0)
  }
  function go(index: number, detail = '', filters: Filters = {}, tab = 0) {
    if (detail && index < 14) {
      const dest = oldRoutes[index] || '/'
      location.assign(dest + (detail ? '?id=' + encodeURIComponent(detail) : ''))
      return
    }
    const qs = new URLSearchParams(filters)
    if (tab) qs.set('tab', String(tab))
    const days = readState().days
    if (days !== 7) qs.set('days', String(days))
    const base = isFrame() ? '' : prefix
    navigate(
      base +
        (routes[index] || '/') +
        (detail ? '/' + encodeURIComponent(detail) : '') +
        (qs.size ? '?' + qs : ''),
    )
  }
  function setFields(fields: Record<string, string | number | null>, reset = true) {
    const url = here()
    if (reset) url.searchParams.delete('page')
    for (const [name, value] of Object.entries(fields)) {
      if (value === null || value === '') url.searchParams.delete(name)
      else url.searchParams.set(name, String(value))
    }
    navigate(url.pathname + url.search, true)
  }
  const changeTab = (tab: number) => setFields({ tab: tab || null, q: null })
  const restore = () => {
    dialog.value?.close()
    address.value = here()
    backStack.value = Boolean(history.state?.enterprise)
  }
  return { routeIndex, localPath, readState, go, setFields, changeTab, backStack, restore }
}
