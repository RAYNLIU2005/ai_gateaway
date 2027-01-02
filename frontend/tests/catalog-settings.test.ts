import { afterEach, expect, it, vi } from 'vitest'
import { can } from '@/lib/access'
import { adminApi } from '@/lib/api'
import { parseSchemaRules } from '@/features/settings/catalog-settings'

const rules = { excluded_schemas: ['public', 'staging'], excluded_prefixes: ['dev_'] }

afterEach(() => vi.unstubAllGlobals())

it('keeps literal names, strips empty lines, and deduplicates entries', () => {
  expect(parseSchemaRules('public\r\n\r\nstaging\npublic\ndev_\n Quoted ')).toEqual({
    values: ['public', 'staging', 'dev_', ' Quoted '],
  })
  expect(parseSchemaRules(' \n')).toEqual({ values: [] })
})

it('bounds lists and each PostgreSQL identifier by byte length', () => {
  expect(parseSchemaRules('表'.repeat(22))).toHaveProperty('error')
  expect(parseSchemaRules('test\u0000name')).toHaveProperty('error')
  expect(
    parseSchemaRules(Array.from({ length: 101 }, (_, i) => `x${i}`).join('\n')),
  ).toHaveProperty('error')
})

it('reserves catalog configuration for the owner and protects writes with CSRF', async () => {
  expect(can('owner', 'manageCatalogSettings')).toBe(true)
  for (const role of ['operator', 'approver', 'auditor'] as const) {
    expect(can(role, 'manageCatalogSettings')).toBe(false)
  }
  const settings = { ...rules, updated_at: '2026-01-01T00:00:00Z' }
  const fetch = vi.fn<(input: string, opts: RequestInit) => Promise<Response>>(async () =>
    Response.json(settings),
  )
  vi.stubGlobal('fetch', fetch)
  await expect(adminApi.catalogSettings()).resolves.toEqual(settings)
  await expect(adminApi.updateCatalogSettings(rules, 'fixture-csrf')).resolves.toEqual(settings)
  const [path, options] = fetch.mock.calls[1]!
  expect(path).toBe('/api/admin/object-catalog/settings')
  expect(options.method).toBe('PATCH')
  expect(new Headers(options.headers).get('X-CSRF-Token')).toBe('fixture-csrf')
  expect(JSON.parse(String(options.body))).toEqual(rules)
})
