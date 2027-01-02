import { h, type VNodeChild as Cell } from 'vue'
import { paths } from './navigation'
import { format, statusIndex, statuses, type Entry } from './model'

export type { Cell }
export type Action = () => void
export function icon(index: number, width = 18) {
  return h(
    'svg',
    {
      width,
      height: width,
      viewBox: '0 0 24 24',
      fill: 'none',
      stroke: 'currentColor',
      'stroke-width': 1.8,
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      'aria-hidden': true,
    },
    [h('path', { d: paths[index] })],
  )
}
export const div = (style: string, ...children: Cell[]) => h('div', { class: style }, children)
export const row = (...children: Cell[]) => div('row', ...children)
export const line = (...children: Cell[]) => div('line', ...children)
export const tag = (label: Cell, tone = '') => h('span', { class: 'tag ' + tone }, [label])
export const note = (label: Cell) => div('note', label)
export const badge = (on: boolean) => tag(on ? '已启用' : '已停用', on ? 'green' : 'amber')
export function status(x: Entry) {
  const i = statusIndex(x)
  return tag(statuses[i] || x.status, ['green', 'amber', 'red'][i])
}
export function button(label: Cell, action: Action, style = '', disabled = false) {
  return h('button', { type: 'button', class: style, onClick: action, disabled }, [label])
}
export const link = (label: Cell, action: Action) => button(label, action, 'link')
export function card(title: string, body: Cell, action?: Cell) {
  return h('section', { class: 'card' }, [title ? line(h('h2', title), action) : null, body])
}
export function table(columns: string, rows: Cell[][]) {
  return rows.length
    ? div(
        'scroll',
        h('table', [
          h('thead', [
            h(
              'tr',
              columns.split(' ').map((x) => h('th', x)),
            ),
          ]),
          h(
            'tbody',
            rows.map((r) =>
              h(
                'tr',
                r.map((v) => h('td', [v])),
              ),
            ),
          ),
        ]),
      )
    : div('empty', '暂无符合条件的记录')
}
export const kv = (pairs: Record<string, Cell>) =>
  div(
    'kv',
    ...Object.entries(pairs).flatMap(([name, value]) => [h('span', name), h('div', [value])]),
  )
export const chips = (values: string[]) => div('chips', ...values.map((v) => tag(v, 'sky')))
export function choice(
  label: string,
  values: string[],
  index: number,
  change: (v: number) => void,
) {
  return h(
    'select',
    {
      'aria-label': label,
      onChange: (e: Event) => change(Number((e.target as HTMLSelectElement).value)),
    },
    values.map((v, i) => h('option', { selected: i === index, value: i }, v)),
  )
}
export function tabs(labels: string[], index: number, change: (id: number) => void, kind = 'tabs') {
  return div(
    kind,
    ...labels.map((label, i) => button(label, () => change(i), i === index ? 'sel' : '')),
  )
}
export function metric(
  name: string,
  value: Cell,
  hint: string,
  shape: number,
  tone: string,
  action: Action,
) {
  return button(
    [
      line(name, h('span', { class: 'icon ' + tone }, [icon(shape)])),
      h('strong', [value]),
      h('small', hint + '　↗'),
    ],
    action,
    'metric',
  )
}
export function chart(values: number[], labels: string[], drill: (i: number) => void) {
  const max = Math.ceil(Math.max(1, ...values) / 400) * 400
  const points = values.map(
    (v, i) => [55 + (i * 520) / (values.length - 1), 190 - (v * 158) / max] as const,
  )
  const path = 'M' + points.map((p) => p.join(',')).join(' L')
  return div(
    'scroll',
    h('svg', { class: 'chart', viewBox: '0 0 620 230', 'aria-label': '请求量趋势' }, [
      h('defs', [
        h('linearGradient', { id: 'fade', x2: '0%', y2: '100%' }, [
          h('stop', { 'stop-color': '#3779f7', 'stop-opacity': 0.25 }),
          h('stop', { offset: 1, 'stop-color': '#3779f7', 'stop-opacity': 0.015 }),
        ]),
      ]),
      ...Array.from({ length: 5 }, (_, i) => [
        h('path', {
          d: 'M50 ' + (190 - i * 39.5) + 'h546',
          stroke: '#e1e8f3',
          'stroke-dasharray': '4 4',
        }),
        h('text', { x: 42, y: 194 - i * 39.5, 'text-anchor': 'end' }, String((max * i) / 4)),
      ]).flat(),
      h('path', { d: path + ' V190 H55Z', fill: 'url(#fade)' }),
      h('path', {
        d: path,
        stroke: '#316ff0',
        'stroke-width': 3,
        fill: 'none',
        'stroke-linejoin': 'round',
      }),
      ...points.map(([x, y], i) =>
        h(
          'g',
          {
            role: 'button',
            tabindex: 0,
            onClick: () => drill(i),
            onKeydown: (e: KeyboardEvent) => {
              if (e.key === 'Enter') drill(i)
            },
          },
          [
            h('title', labels[i] + ' · ' + values[i] + ' 次'),
            h('circle', {
              cx: x,
              cy: y,
              r: 4,
              fill: 'white',
              stroke: '#316ff0',
              'stroke-width': 3,
            }),
            h('text', { x, y: y - 13, 'text-anchor': 'middle' }, format(values[i] ?? 0)),
            h('text', { x, y: 216, 'text-anchor': 'middle' }, labels[i]),
          ],
        ),
      ),
    ]),
  )
}
export function matchesPage<T>(
  list: T[],
  page: number,
  change: (v: number) => void,
  render: (records: T[]) => Cell,
) {
  const total = Math.max(1, Math.ceil(list.length / 12)),
    at = Math.min(total - 1, Math.max(0, page))
  return [
    render(list.slice(at * 12, at * 12 + 12)),
    line(
      h('small', '共 ' + format(list.length) + ' 条'),
      row(
        at ? button('上一页', () => change(at - 1)) : null,
        at + 1 + ' / ' + total,
        at < total - 1 ? button('下一页', () => change(at + 1)) : null,
      ),
    ),
  ]
}
