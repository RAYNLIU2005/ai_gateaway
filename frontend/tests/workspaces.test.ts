// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { loadWorkspace } from '@/workspaces/enterprise/api'
import { useNavigation } from '@/workspaces/enterprise/use-navigation'

afterEach(() => {
  vi.unstubAllGlobals()
  history.replaceState(null, '', '/')
})

it('loads employee data without accessing admin resources', async () => {
  const fetch = vi.fn(async (path: string) => {
    if (path === '/api/me') return Response.json({ name: 'employee' })
    if (path === '/api/me/workspace') return Response.json({})
    if (path.startsWith('/api/me/sql-requests?'))
      return Response.json({ items: [{ id: 'q' }], total: 1 })
    throw new Error(path)
  })
  vi.stubGlobal('fetch', fetch)
  const view = await loadWorkspace(true, new AbortController().signal, vi.fn())
  expect(view.user.role).toBe('employee')
  expect(view.logs).toEqual([])
  expect(view.calls).toEqual([{ id: 'q', channel: 'mcp' }])
  expect(fetch).toHaveBeenCalledTimes(3)
})

it('counts MCP queries only once in the admin workspace', async () => {
  vi.stubGlobal('fetch', async (path: string) => {
    if (path.startsWith('/api/admin/mcp-calls?'))
      return Response.json({ items: [{ query_id: 'q' }], total: 1 })
    if (path.startsWith('/api/admin/enterprise/requests?'))
      return Response.json({
        items: [
          { channel: 'mcp', id: 'q' },
          { channel: 'feishu', id: 'f' },
        ],
        total: 2,
      })
    return Response.json({})
  })
  const view = await loadWorkspace(false, new AbortController().signal, vi.fn())
  expect(view.calls).toHaveLength(1)
  expect(view.logs).toEqual([{ channel: 'feishu', id: 'f' }])
})

it('keeps workspace prefixes and date scope when navigating', () => {
  vi.stubGlobal('scrollTo', vi.fn())
  history.replaceState(null, '', '/enterprise/?days=3')
  const admin = useNavigation(false, ref<HTMLDialogElement>(), () => false)
  admin.go(14, 'user 1')
  expect(location.pathname).toBe('/enterprise/enterprise-users/user%201')
  expect(admin.routeIndex()).toBe(14)
  expect(admin.readState().days).toBe(3)
  history.replaceState(null, '', '/me?page=3')
  const personal = useNavigation(true, ref<HTMLDialogElement>(), () => false)
  personal.setFields({ q: 'table' })
  expect(personal.readState().page).toBe(0)
  personal.go(22)
  expect(location.pathname).toBe('/me/queries')
})
