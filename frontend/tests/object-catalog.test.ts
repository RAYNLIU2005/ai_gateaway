import { afterEach, expect, it, vi } from 'vitest'
import { list } from '@/lib/api'
import { catalogObjectKey } from '@/features/catalog/object-catalog'

const sync = { status: 'failed', last_attempt_at: '2026-11-27T02:15:00Z', last_success_at: null }
const result = { items: [], total: 0, limit: 20, offset: 0 }

afterEach(() => vi.unstubAllGlobals())

it('sends schema, keyword and kind filters to the server and preserves synchronization state', async () => {
  const fetch = vi.fn<(input: string) => Promise<Response>>(async () =>
    Response.json({ ...result, sync }),
  )
  vi.stubGlobal('fetch', fetch)
  const page = await list('object-catalog', {
    limit: 20,
    offset: 0,
    catalog_schema: 'dwd',
    catalog_kind: 'materialized_view',
    catalog_search: 'A/B & C',
  })
  const url = new URL(fetch.mock.calls[0]![0], 'http://fixture.invalid')
  expect(url.pathname).toBe('/api/admin/object-catalog')
  expect(Object.fromEntries(url.searchParams)).toEqual({
    limit: '20',
    offset: '0',
    schema: 'dwd',
    kind: 'materialized_view',
    search: 'A/B & C',
  })
  expect(page.sync).toEqual(sync)
})

it('keeps quoted object identity and filters in a scoped authorization request', async () => {
  const fetch = vi.fn<(input: string) => Promise<Response>>(async () => Response.json(result))
  vi.stubGlobal('fetch', fetch)
  const object = { schema: 'Schema.One', object_name: 'A/B & C' }
  await list('object-catalog/grants', {
    limit: 20,
    offset: 0,
    object_grants: { ...object, subject_type: 'group', include_inactive: true },
  })
  const url = new URL(fetch.mock.calls[0]![0], 'http://fixture.invalid')
  expect(url.pathname).toBe('/api/admin/object-catalog/grants')
  expect(Object.fromEntries(url.searchParams)).toEqual({
    ...object,
    limit: '20',
    offset: '0',
    subject_type: 'group',
    include_inactive: 'true',
  })
  expect(catalogObjectKey({ schema: 'a.b', object_name: 'c' })).not.toBe(
    catalogObjectKey({ schema: 'a', object_name: 'b.c' }),
  )
})
