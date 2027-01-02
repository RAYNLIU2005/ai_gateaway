import type { Entry, CatalogItem } from './contracts'
export function objectName(o: Pick<CatalogItem, 'schema' | 'object_name'>) {
  return o.schema + '.' + o.object_name
}
export const dateParts = (s: string) =>
  new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(new Date(s))
export const day = (date: string) => dateParts(date).slice(5, 10).replace('-', '/')
export const clock = (row: { created_at: string }) =>
  day(row.created_at) + ' ' + dateParts(row.created_at).slice(-8)
export const statuses = ['成功', '拒绝', '失败']
export const statusIndex = (x: Entry) =>
  x.status === 'succeeded'
    ? 0
    : x.status === 'denied'
      ? 1
      : ['failed', 'timed_out', 'cancelled'].includes(x.status)
        ? 2
        : 3
export const matches = (values: unknown[], query: string) =>
  values.join(' ').toLocaleLowerCase().includes(query.toLocaleLowerCase())
export const format = (n: number) => n.toLocaleString('en-US')
export const percent = (n: number, d: number) => (d ? ((100 * n) / d).toFixed(2) + '%' : '—')
export const recent = (rows: Entry[], end: string, days: number) => {
  const date = dateParts(end).slice(0, 10)
  const until = Date.parse(date + 'T00:00:00+08:00') + 86400000
  return rows.filter(
    (row) =>
      Date.parse(row.created_at) >= until - 86400000 * days && Date.parse(row.created_at) < until,
  )
}
