import {
  defineComponent,
  h,
  ref,
  shallowRef,
  onMounted,
  onUnmounted,
  nextTick,
  type PropType,
} from 'vue'
import { names, groups, routes } from './navigation'
import {
  loadWorkspace,
  request,
  ResponseError,
  type View,
  type Session,
  type DemoFrame,
  type Entry,
  type Grant,
  type Application,
  type CatalogItem,
  type Employee,
  objectName,
  format,
  day,
  clock,
  recent,
  statusIndex,
  statuses,
  matches,
  percent,
} from './model'
import {
  div,
  metric,
  icon,
  line,
  row,
  link,
  button,
  card,
  table,
  tag,
  kv,
  note,
  badge,
  choice,
  tabs,
  status,
  chips,
  matchesPage,
  chart,
  type Cell,
} from './widgets'
import './theme.css'

const group = (i: number) =>
  i === 13
    ? 2
    : i < 3
      ? 0
      : i < 7
        ? 1
        : i < 9
          ? 2
          : i < 11
            ? 3
            : i < 14
              ? 4
              : i === 15
                ? 2
                : i === 16
                  ? 3
                  : i === 23
                    ? 6
                    : i >= 18
                      ? 5
                      : 1
const section = (i: number) => groups[group(i)]
const pages = [0, 1, 2, 3, 14, 4, 5, 17, 6, 7, 15, 8, 9, 16, 10, 11, 12]
const oldRoutes = [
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
const historyStates = [
  'queued',
  'submitted',
  'effective',
  'rejected',
  'withdrawn',
  'approved_pending_grant',
  'review',
  'expired',
]
const progress = (a: Application) => {
  const index = historyStates.indexOf(a.state)
  return tag(
    ['待送达', '审批中', '已生效', '已拒绝', '已撤回', '待写入', '待核对', '已过期'][index] ||
      a.state,
    ['amber', 'sky', 'green', 'red', '', 'amber', 'amber', ''][index],
  )
}
const inFlight = (x: Application) =>
  ['queued', 'submitted', 'approved_pending_grant', 'review'].includes(x.state)
const target = (v: { schema: string; object_name: string }) => ({
  schema: v.schema,
  table: v.object_name,
})
type Filters = Record<string, string>
type Dialog = { title: string; render: () => Cell; wide: boolean }
type Action = () => void
type Body = Record<string, unknown>

export default defineComponent({
  name: 'EnterpriseWorkspace',
  props: { frame: Object as PropType<DemoFrame> },
  setup(props) {
    const personal = location.pathname === '/me' || location.pathname.startsWith('/me/')
    const screen = shallowRef<View>()
    const user = ref<Session>()
    const failure = ref<ResponseError>()
    const busy = ref(false)
    const alert = ref('')
    const notification = ref('')
    const dialog = ref<HTMLDialogElement>()
    const overlay = shallowRef<Dialog>()
    const stamp = ref(0)

    let timer: ReturnType<typeof setTimeout>
    let controller: AbortController | undefined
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
      const base = props.frame ? '' : prefix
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
    const jump = (label: string, pg: number, detail = '', tab = 0) =>
      link(label, () => go(pg, detail, {}, tab))
    const close = () => dialog.value?.close()
    // Keep the subject column visible behind a dialog on narrow screens.
    // Restore the triggering cell's horizontal position on dismissal.
    let previousScroll: { container: HTMLElement; left: number } | undefined
    function show(label: string, render: () => Cell, wide = false) {
      alert.value = ''
      overlay.value = { title: label, render, wide }
      void nextTick(() => {
        if (!dialog.value) return
        if (!dialog.value.open) {
          const container = document.activeElement?.closest<HTMLElement>('.scroll')
          if (container?.scrollLeft) {
            previousScroll = { container, left: container.scrollLeft }
            container.scrollLeft = 0
          }
          dialog.value.showModal()
        }
        dialog.value.scrollTop = 0
      })
    }
    const cancel = (text: string, save: Action) =>
      div('end', button('取消', close), button(text, save, 'blue', busy.value))
    const toast = (t: string) => {
      notification.value = t
      clearTimeout(timer)
      timer = setTimeout(() => (notification.value = ''), 2700)
    }
    async function refresh() {
      controller?.abort()
      const task = (controller = new AbortController())
      failure.value = undefined
      screen.value = undefined
      try {
        const fresh = await loadWorkspace(personal, task.signal, (identity) => {
          if (!task.signal.aborted) user.value = identity
        })
        if (!task.signal.aborted) screen.value = fresh
      } catch (e) {
        if (task.signal.aborted) return
        const err =
          e instanceof ResponseError ? e : new ResponseError(503, '—', '读取失败，请稍后重试。')
        if (err.status === 401 && !props.frame) {
          location.replace(personal ? '/api/me/login' : '/login')
          return
        }
        failure.value = err
      }
    }
    async function save(path: string, method: string, payload?: Body, success?: Action) {
      if (busy.value) return
      busy.value = true
      alert.value = ''
      try {
        await request(path, method, payload, user.value?.csrf_token)
        close()
        await refresh()
        success?.()
        toast('变更已保存')
      } catch (e) {
        alert.value =
          e instanceof ResponseError
            ? e.status === 409
              ? '记录已更新，请刷新后重新确认。'
              : e.message + ' · ' + e.id
            : '提交结果未知，请按编号核对。'
        if (!dialog.value?.open) toast(alert.value)
      } finally {
        busy.value = false
      }
    }
    async function signOut() {
      if (personal) await request('me/logout', 'POST', {}, user.value?.csrf_token)
      else await request('admin/auth/logout', 'POST', undefined, user.value?.csrf_token)
      screen.value = undefined
      user.value = undefined
      location.replace('/login')
    }
    const restore = () => {
      close()
      address.value = here()
      backStack.value = Boolean(history.state?.enterprise)
    }
    onMounted(() => {
      window.addEventListener('popstate', restore)
      void refresh()
    })
    onUnmounted(() => {
      controller?.abort()
      window.removeEventListener('popstate', restore)
      clearTimeout(timer)
      document.body.classList.remove('open')
    })
    function heading(label: string, desc = '', extra?: Cell) {
      return div(
        'line title',
        h('div', [
          backStack.value ? button('‹ 返回', () => history.back(), 'flat') : null,
          h('h1', label),
          h('p', desc),
        ]),
        extra,
      )
    }
    function finder(placeholder: string) {
      const search = () =>
        setFields({ q: document.querySelector<HTMLInputElement>('#query')?.value.trim() || null })
      return div(
        'tool',
        h('input', {
          id: 'query',
          placeholder,
          value: readState().query,
          onKeydown: (e: KeyboardEvent) => {
            if (e.key === 'Enter') search()
          },
        }),
        button('搜索', search, 'blue'),
        button('重置', () => setFields({ q: null })),
      )
    }
    function shell(pg: number, content: Cell) {
      const who = user.value
      const employee = personal
      const owner = who?.role === 'owner'
      const nav = employee
        ? [18, 19, 20, 21, 22, 23]
        : pages.filter((i) => owner || ![8, 11, 12].includes(i))
      const brand = div('brand', icon(16, 36), 'Gateway')
      const menu: Cell[] = [brand]
      let last = -1
      for (const index of nav) {
        const g = group(index)
        if (last !== g) menu.push(h('small', groups[g]))
        last = g
        const shape = index < 14 ? index : [3, 7, 9, 6, 0, 7, 5, 6, 1, 12][index - 14]
        menu.push(
          button(
            [icon(shape ?? 0), names[index]],
            () => go(index),
            index === pg || (pg === 13 && index === 7) ? 'active' : '',
          ),
        )
      }
      const hide = () => document.body.classList.remove('open')
      const name = who?.username || ''
      return [
        h('div', { class: 'scrim', onClick: hide }),
        h('aside', [
          ...menu,
          div(
            'foot',
            props.frame
              ? props.frame.frame('footer')
              : button([icon(1), '使用帮助'], () =>
                  show('使用帮助', () => [
                    note('开发者请在 MCP 接入页复制服务地址，在客户端发起企业认证。'),
                    jump('接入指南 →', 19),
                  ]),
                ),
          ),
        ]),
        h('main', [
          h('header', [
            row(
              button(icon(15), () => document.body.classList.toggle('open'), 'mobile'),
              h('span', { class: 'crumb' }, section(pg) + '　/　' + names[pg]),
              props.frame?.frame('channel'),
            ),
            row(
              props.frame?.header() || [
                h('span', { class: 'avatar' }, name.slice(0, 1)),
                h('span', name),
                h(
                  'a',
                  { href: personal ? '/enterprise/' : '/me' },
                  personal ? '管理空间' : '我的工作台',
                ),
              ],
              button(
                '退出',
                () => {
                  if (props.frame) props.frame.reset()
                  else void signOut().catch(() => toast('退出失败，请重试'))
                },
                'flat',
              ),
            ),
          ]),
          h('div', { id: 'page' }, [content]),
        ]),
      ]
    }
    function work(view: View, pg: number): Cell {
      const { data, user: identity, calls, logs } = view
      const { users, objects, applications, grants, clients, devices = [], service } = data
      const { days, page, filters, tab, query } = readState()
      const owner = identity.role === 'owner',
        operator = owner || identity.role === 'operator'
      const account = users[0]!
      const tools = service.available_tools
      const visibleTools = tools.filter((t) => service.tools.includes(t))
      const known = users.find(
        (u) => encodeURIComponent(u.id) === (localPath().split('/')[2] || ''),
      )
      const admin = (id: string) => 'admin/enterprise-users/' + id
      const callList = recent(calls, data.generated_at, days)
      const sql = callList.filter((c) => c.query_id)
      const legacy = recent(logs, data.generated_at, days)
      const channel = filters.channel || ''
      const activity =
        channel === 'mcp'
          ? sql
          : channel === 'feishu'
            ? legacy.filter((x) => x.channel === 'feishu')
            : sql.concat(legacy)
      const personalSQL = personal ? sql : sql.filter((c) => c.employee === known?.id)
      const userName = (id?: string) => {
        const entry = users.find((x) => x.id === id)
        return entry ? jump(entry.display_name, 14, entry.id) : '未知'
      }
      const evidence = (x: Entry) => x.query_id || x.id
      const requestLink = (x: Entry) => link(evidence(x), () => queryView(x))
      const employeeName = (x: Entry) => {
        const u = users.find((u) => u.id === x.employee)
        return (x.actor_name || u?.display_name || '未知') + ' · ' + (u?.account || '—')
      }
      const obj = (x: Entry) => x.objects?.join('、') || '—'
      const period = () =>
        tabs(
          ['今天', '近 3 天', '近 7 天'],
          [1, 3, 7].indexOf(days),
          (i) => setFields({ days: [1, 3, 7][i]!, d: null, hour: null }),
          'pill',
        )
      const channels = () =>
        tabs(
          ['全部渠道', '飞书', '企业 MCP'],
          ['', 'feishu', 'mcp'].indexOf(channel),
          (i) => go(pg, '', { channel: ['', 'feishu', 'mcp'][i] || '' }),
          'pill',
        )
      const paginate = <T>(rows: T[], render: (x: T[]) => Cell) =>
        matchesPage(rows, page, (v) => setFields({ page: v }, false), render)
      const sqlTable = (list: Entry[], mine = false) =>
        table(
          '时间 渠道 客户端或应用 ' + (mine ? '' : '授权主体 ') + '对象 状态 耗时 请求编号',
          list.map((x) => {
            const m = x.channel === 'mcp'
            return [
              clock(x),
              tag(m ? 'MCP' : x.channel === 'feishu' ? '飞书' : '未知', m ? 'sky' : ''),
              m ? x.client : link(x.client, () => go(7, x.client)),
              ...(mine ? [] : [m ? userName(x.employee) : link(x.actor, () => go(3, x.actor))]),
              obj(x),
              status(x),
              x.elapsed_ms == null ? '—' : x.elapsed_ms + ' ms',
              requestLink(x),
            ]
          }),
        )
      const callTable = (list: Entry[]) =>
        table(
          '时间 企业用户 客户端 工具 结果 调用编号 SQL请求',
          list.map((x) => [
            clock(x),
            userName(x.employee),
            x.client,
            x.tool,
            status(x),
            link(x.id, () => trace(x)),
            x.query_id ? requestLink(x) : '无 SQL',
          ]),
        )
      const latest = (a: Entry, b: Entry) => b.created_at.localeCompare(a.created_at)
      const busyApplications = applications.filter(inFlight)
      const pct = (list: Entry[]) =>
        percent(list.filter((x) => !statusIndex(x)).length, list.length)
      const backTo = (i: number) => () => go(i)
      const confirm = (title: string, warn: string, scope: string, submit: Action) =>
        show(title, () => [note(warn), kv({ 影响范围: scope }), cancel('确认变更', submit)])
      function trace(x: Entry) {
        show(
          '调用追踪 · ' + x.id,
          () => [
            row(tag('企业 MCP', 'sky'), status(x)),
            kv({
              企业用户: employeeName(x),
              客户端: x.client,
              工具: x.tool,
              会话: x.instance || '未提供',
              任务标识: x.trace_id || '未提供',
              调用时间: clock(x),
            }),
            h('h3', '关联执行'),
            x.query_id
              ? kv({
                  请求编号: requestLink(x),
                  数据对象: obj(x),
                  结果: status(x),
                  耗时: x.elapsed_ms + ' ms',
                })
              : note('仅访问授权对象目录，无 SQL 请求。'),
            note('任务边界未知时不计算任务数。会话与用户任务分开记录。'),
          ],
          true,
        )
      }
      function queryView(x: Entry) {
        let original = ''
        if (x.channel !== 'mcp') {
          location.assign('/sql-requests?request_id=' + encodeURIComponent(x.id))
          return
        }
        const reason = statusIndex(x)
        show(
          'SQL 请求 · ' + evidence(x),
          () => {
            void stamp.value
            return [
              row(status(x), tag('企业 MCP', 'sky'), x.tool),
              kv({
                请求主体: employeeName(x),
                客户端: x.client,
                发生时间: clock(x),
                数据对象: obj(x),
                授权依据: x.reason || (reason === 1 ? '未命中有效个人授权' : '执行时授权快照'),
                耗时: x.elapsed_ms + ' ms',
                返回行数: reason ? '—' : x.row_count,
                错误码: x.error_code || '—',
              }),
              note(
                [
                  '执行成功，查询结果不写入审计。',
                  '请求当时未获授权，未连接业务库。后续授权不改变历史。',
                  '执行失败，请先按请求编号核对状态。',
                ][reason] || '请求尚未完成。',
              ),
              personal
                ? reason === 1
                  ? button('查看目录与权限', backTo(20), 'blue')
                  : null
                : row(
                    button('调用追踪', () => trace(x), 'blue'),
                    userName(x.employee),
                    owner
                      ? original
                        ? h('pre', original)
                        : button('查看原文 · 记录审计', async () => {
                            try {
                              original = (
                                await request<{ sql: string }>(
                                  'admin/enterprise-queries/' + evidence(x) + '/original',
                                )
                              ).sql
                              stamp.value++
                            } catch {
                              alert.value = '原文不可用或已过期'
                            }
                          })
                      : null,
                  ),
            ]
          },
          true,
        )
      }
      function listView() {
        const audit = pg === 16,
          mine = pg === 22
        const pick = (key: string, v: string[], label: string) =>
          choice(label, ['全部' + label, ...v], Number(filters[key] ?? -1) + 1, (i) =>
            setFields({ [key]: i ? i - 1 : null }),
          )
        const reset = () => go(pg, '', channel ? { channel } : {})
        const entries = (audit ? callList : mine ? personalSQL : activity)
          .filter((x) => {
            const u = users[Number(filters.emp)]
            return (
              (!filters.emp || u?.id === x.employee) &&
              (!filters.z || Number(filters.z) === statusIndex(x)) &&
              (!filters.c || clients[Number(filters.c)] === x.client) &&
              (!filters.tool || tools[Number(filters.tool)] === x.tool) &&
              (!filters.bad || statusIndex(x)) &&
              (!filters.d || day(x.created_at) === filters.d) &&
              (!filters.hour || Math.floor(+clock(x).slice(-8, -6) / 2) === Number(filters.hour)) &&
              matches([x.id, x.query_id, x.client, x.actor, x.actor_name, obj(x)], query)
            )
          })
          .sort(latest)
        return [
          heading(
            names[pg]!,
            audit
              ? '按工具调用计数 · 目录发现不产生 SQL 请求'
              : mine
                ? '仅显示本人以企业身份执行的 SQL'
                : '按请求计数 · 点击请求编号查看授权与执行证据',
            period(),
          ),
          mine || audit ? null : channels(),
          card('', [
            row(
              pick('z', statuses, '状态'),
              pick('c', clients, '客户端'),
              mine
                ? null
                : pick(
                    'emp',
                    users.map((u) => u.display_name),
                    '员工',
                  ),
              audit ? pick('tool', tools, '工具') : null,
              button('重置筛选', reset),
            ),
            filters.bad || filters.hour || filters.d
              ? note(
                  filters.bad
                    ? '已筛选异常'
                    : filters.d ||
                        String(Number(filters.hour) * 2).padStart(2, '0') + ' 时起两小时',
                )
              : null,
            finder('编号、用户、对象或应用'),
            paginate(entries, (list) => (audit ? callTable(list) : sqlTable(list, mine))),
          ]),
        ]
      }
      function statistics() {
        const n = activity.length,
          good = activity.filter((x) => !statusIndex(x)).length,
          bad = activity.filter((x) => statusIndex(x) === 1).length
        const drill = (i: number, filters: Filters = {}) =>
          go(i, '', { ...(channel ? { channel } : {}), ...filters })
        const metrics = div(
          'cards',
          ...['SQL 请求量', '执行成功率', '策略与权限拒绝', '执行失败'].map((label, i) =>
            metric(
              label,
              [format(n), percent(good, n), bad, n - good - bad][i],
              ['不含纯目录调用', format(good) + ' 次成功', '核对授权与策略', '查看失败请求'][i]!,
              [13, 5, 14, 1][i]!,
              ['', 'green', 'amber', 'red'][i]!,
              () => drill(1, i ? { z: String(i - 1) } : {}),
            ),
          ),
        )
        const dates = Array.from({ length: days }, (_, i) =>
          day(new Date(Date.parse(data.generated_at) - (days - i - 1) * 86400000).toISOString()),
        )
        const labels =
          days === 1
            ? Array.from(
                { length: Math.floor(+datePartsHour() / 2) + 1 },
                (_, i) => String(i * 2).padStart(2, '0') + ' 时',
              )
            : dates
        function datePartsHour() {
          return clock({ created_at: data.generated_at }).slice(-8, -6)
        }
        const values = labels.map(
          (d, i) =>
            activity.filter((x) =>
              days === 1 ? Math.floor(+clock(x).slice(-8, -6) / 2) === i : day(x.created_at) === d,
            ).length,
        )
        const total = legacy.length + sql.length
        const channelsTable = card(
          'SQL 渠道分布',
          table(
            '访问渠道 请求量 流量占比 成功 拒绝 失败 成功率',
            [
              legacy.filter((x) => x.channel === 'feishu'),
              sql,
              legacy.filter((x) => x.channel === 'unknown'),
            ]
              .filter((rows, i) => i < 2 || rows.length)
              .map((list, i) => {
                const ratio = percent(list.length, total)
                return [
                  i === 2
                    ? '未知'
                    : link(i ? '企业 MCP' : '飞书', () =>
                        drill(1, { channel: i ? 'mcp' : 'feishu' }),
                      ),
                  format(list.length),
                  [h('span', { class: 'bar' }, [h('b', { style: { width: ratio } })]), ratio],
                  ...statuses.map((_, j) => list.filter((x) => statusIndex(x) === j).length),
                  pct(list),
                ]
              }),
          ),
          jump('查看工具调用 →', 16),
        )
        const counts = div(
          'pair',
          card(
            '请求量趋势',
            chart(values, labels, (i) =>
              drill(1, days === 1 ? { hour: String(i) } : { d: labels[i]! }),
            ),
            link('统计分析 ↗', () => drill(2)),
          ),
          card('企业 MCP', [
            kv({
              工具调用: callList.length + ' 次',
              'SQL 请求': sql.length + ' 次',
              活跃员工: new Set(callList.map((x) => x.employee)).size + ' 人',
              待处理申请: busyApplications.length + ' 笔',
            }),
            row(jump('调用审计 →', 16), jump('企业审批 →', 17)),
          ]),
        )
        const times = activity
          .flatMap((x) => (x.elapsed_ms == null ? [] : [x.elapsed_ms]))
          .sort((a, b) => a - b)
        const quantile = (k: number) =>
          times.length ? times[Math.ceil(times.length * k) - 1] + ' ms' : '—'
        const ranks = () => [
          div(
            'pair',
            ...[clients, tools].map((items, k) =>
              card(
                k ? '工具使用量' : '客户端使用量',
                table(
                  '名称 调用次数 SQL请求 拒绝',
                  items.map((label, i) => {
                    const all = callList.filter((x) => (k ? x.tool : x.client) === label)
                    return [
                      link(label, () => go(16, '', { [k ? 'tool' : 'c']: String(i) })),
                      all.length,
                      all.filter((x) => x.query_id).length,
                      all.filter((x) => statusIndex(x) === 1).length,
                    ]
                  }),
                ),
                tag('企业 MCP', 'sky'),
              ),
            ),
          ),
          card('SQL 耗时分布', [
            kv({ 中位耗时: quantile(0.5), 'P95 耗时': quantile(0.95) }),
            note('按请求计数，含有耗时记录的拒绝及失败。点击上方渠道查看对应明细。'),
          ]),
          card(
            '员工访问排行',
            table(
              '企业用户 部门 工具调用 SQL请求 拒绝 成功率',
              users
                .flatMap((u, i) => {
                  const queries = sql.filter((x) => x.employee === u.id)
                  return queries.length
                    ? [
                        [
                          userName(u.id),
                          u.department,
                          link(String(callList.filter((x) => x.employee === u.id).length), () =>
                            go(16, '', { emp: String(i) }),
                          ),
                          link(String(queries.length), () =>
                            go(1, '', { channel: 'mcp', emp: String(i) }),
                          ),
                          queries.filter((x) => statusIndex(x) === 1).length,
                          pct(queries),
                        ],
                      ]
                    : []
                })
                .sort(
                  (a, b) =>
                    Number((b[3] as { children: unknown }).children) -
                    Number((a[3] as { children: unknown }).children),
                ),
            ),
            tag('企业 MCP', 'sky'),
          ),
        ]
        const [yyyy, mm, dd] = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' })
          .format(new Date(data.generated_at))
          .split('-')
          .map(Number)
        const stamp = yyyy + ' 年 ' + mm + ' 月 ' + dd + ' 日'
        return [
          heading(
            names[pg]!,
            stamp +
              '　' +
              datePartsHour() +
              ':' +
              clock({ created_at: data.generated_at }).slice(-5, -3) +
              ' 更新 · 北京时间',
            period(),
          ),
          channels(),
          metrics,
          pg === 0 ? counts : null,
          channel ? null : channelsTable,
          pg === 2
            ? ranks()
            : card(
                '最近异常',
                sqlTable(
                  activity
                    .filter((x) => statusIndex(x))
                    .sort(latest)
                    .slice(0, 5),
                ),
                link('查看全部异常 →', () => drill(1, { bad: '1' })),
              ),
        ]
      }
      const activeGrants = (u: Employee) => grants.filter((g) => g.employee === u.id)
      const employeeLabel = (x: Employee) => x.display_name + ' · 企业个人'
      const who = (x: Employee) => x.display_name + ' · ' + x.account
      const current = (x: Employee) => x.enabled && x.directory_active
      const endpoint = service.address || '服务地址未配置'
      const mine = applications.filter((a) => a.employee === account?.id)
      const pending = (u: Employee) => busyApplications.filter((a) => a.employee === u.id)
      const scopeFor = (item: CatalogItem) =>
        activeGrants(account).filter(
          (g) => Boolean(item.generation) && g.generation === item.generation,
        )
      const sessionList = devices.filter(
        (d) => !d.revoked_at && Date.parse(d.expires_at) > Date.parse(data.generated_at),
      )
      const connected = (client: string) => sessionList.find((d) => d.client === client)
      const stateTag = (client: string) =>
        connected(client) ? tag('已授权', 'green') : tag('未授权')
      const detailAccount = (u: Employee) =>
        u.display_name + '　/　' + u.department + '　/　企业个人'
      const responseIdentity = account ? who(account) : ''
      const instructions = () => note('请在客户端发起授权并核对企业认证页面的请求范围。')
      function applicationsTable(items: Application[]) {
        return table(
          '申请编号 申请人 数据对象 申请原因 进度 操作',
          items.map((a) => [
            a.id,
            users.find((u) => u.id === a.employee)?.display_name || a.employee,
            objectName(a),
            a.reason,
            progress(a),
            link('查看进度', () => progressView(a)),
          ]),
        )
      }
      function progressView(a: Application) {
        show('审批进度 · ' + a.id, () => [
          kv({
            企业个人: users.find((u) => u.id === a.employee)?.display_name,
            申请对象: objectName(a),
            申请原因: a.reason,
            当前状态: progress(a),
          }),
          div(
            'timeline',
            h('p', '网关已登记申请'),
            h('p', a.oa_id ? '已送达飞书 OA' : '等待 OA 收单'),
            h('p', '网关确认通过并写入权限后才可查询'),
          ),
          note('审批决定由飞书 OA 同步。此处不提供手工通过入口。'),
          a.error_code ? note(a.error_code) : null,
          !props.frame ? kv({ 飞书单号: a.oa_id || '尚未返回', 登记时间: a.created_at }) : null,
        ])
      }
      function staff() {
        if (!known) {
          return [
            heading(
              '企业用户',
              '企业 LDAP 认证 · 与飞书个人、群聊分别授权',
              jump('企业审批 →', 17),
            ),
            card('', [
              finder('姓名、企业账号或部门'),
              table(
                '姓名 企业账号 部门 目录来源 状态 授权对象 操作',
                users
                  .filter((u) => matches([u.display_name, u.account, u.department], query))
                  .map((u) => [
                    userName(u.id),
                    u.account,
                    u.department,
                    'LDAP',
                    badge(current(u)),
                    new Set(activeGrants(u).map(objectName)).size,
                    jump('查看详情 →', 14, u.id),
                  ]),
              ),
            ]),
          ]
        }
        const u = known,
          on = current(u)
        const toggle = () =>
          confirm(
            '变更用户状态',
            on ? '停用后拒绝新的访问并撤销现有会话。' : '恢复访问资格，登录需重新认证。',
            u.display_name,
            () => void save(admin(u.id), 'PATCH', { enabled: !on, version: u.version }),
          )
        const sources = activeGrants(u)
        function manageObjects() {
          const items = data.catalog || []
          let i = 0
          show('企业目录可见范围', () => {
            void stamp.value
            return [
              note('允许发现仅公开名称和类型。读取仍需要本人有效授权。'),
              h('label', [
                '数据对象',
                choice('数据对象', items.map(objectName), i, (k) => {
                  i = k
                  stamp.value++
                }),
              ]),
              items[i]
                ? note(items[i]!.discoverable ? '当前可发现' : '当前未开放发现')
                : note('当前目录为空'),
              items[i]
                ? cancel(
                    items[i]!.discoverable ? '停止发现' : '允许发现',
                    () =>
                      void save('admin/enterprise-visibility', 'PUT', {
                        ...target(items[i]!),
                        discoverable: !items[i]!.discoverable,
                      }),
                  )
                : null,
            ]
          })
        }
        function bind() {
          let value = ''
          show('核验审批身份', () => [
            kv({ 企业账号: u.account, 映射状态: u.mapped ? '已核验' : '待核验' }),
            note('填写当前租户已核验的 OA open_id。请核对目录稳定标识，避免同名账号误绑定。'),
            h('label', [
              'OA open_id',
              h('input', {
                onInput: (e: Event) => (value = (e.target as HTMLInputElement).value.trim()),
              }),
            ]),
            cancel('确认映射', () => {
              if (!value) {
                alert.value = '需要已核验的 OA 标识'
                return
              }
              void save(admin(u.id) + '/oa-binding', 'PUT', { identity: value, version: u.version })
            }),
          ])
        }
        function remove(g: Grant) {
          const left = sources.filter((x) => x.id !== g.id && x.generation === g.generation).length
          confirm(
            '撤销个人授权',
            '后续查询将重新核验权限，历史不变。' +
              (left ? ' 尚有 ' + left + ' 项来源，该对象仍可读。' : ''),
            u.display_name + ' · ' + objectName(g),
            () =>
              void save(
                admin(u.id) +
                  '/grants/' +
                  g.id +
                  '/sources/' +
                  g.generation +
                  '?version=' +
                  u.version,
                'DELETE',
              ),
          )
        }
        function direct() {
          const options = objects.filter(
            (v) =>
              v.generation &&
              ![...sources, ...pending(u)].some((x) => objectName(x) === objectName(v)),
          )
          let selected = 0,
            reason = ''
          show('企业个人直接授权', () => [
            kv({ 授权给: u.display_name, 权限: '只读 SELECT' }),
            options.length
              ? [
                  h('label', [
                    '数据对象',
                    choice('数据对象', options.map(objectName), selected, (i) => (selected = i)),
                  ]),
                  props.frame
                    ? null
                    : h('label', [
                        '变更原因',
                        h('input', {
                          maxlength: 300,
                          onInput: (e: Event) =>
                            (reason = (e.target as HTMLInputElement).value.trim()),
                        }),
                      ]),
                  note('仅对该员工的企业身份生效。已授权和审批中的对象不重复列出。'),
                  cancel('确认授权', () => {
                    if (!reason && !props.frame) {
                      alert.value = '请填写变更原因'
                      return
                    }
                    void save(admin(u.id) + '/grants', 'POST', {
                      ...target(options[selected]!),
                      reason,
                      version: u.version,
                    })
                  }),
                ]
              : div('empty', '已授权全部可选对象'),
          ])
        }
        return [
          heading(
            u.display_name,
            u.account + '　/　' + u.department,
            owner ? button(on ? '停用用户' : '恢复用户', toggle) : null,
          ),
          card(
            '企业个人身份',
            kv({
              主体编号: u.id,
              认证来源: '企业 LDAP',
              账号状态: badge(on),
              权限范围: '独立个人授权 · 不继承飞书权限',
            }),
            link('调用审计 →', () => go(16, '', { emp: String(users.indexOf(u)) })),
          ),
          tabs(['对象权限', '审批进度', 'SQL 记录'], tab, changeTab),
          card(
            '',
            tab === 1
              ? applicationsTable(applications.filter((a) => a.employee === u.id))
              : tab === 2
                ? paginate(personalSQL, sqlTable)
                : [
                    !on ? note('当前账号已停用，已有授权不可用。') : null,
                    table(
                      '数据对象 类型 授权方式 状态 操作',
                      sources.map((g) => [
                        objectName(g),
                        '只读 SELECT',
                        g.application ? '审批授权' : '直接授权',
                        on ? tag('有效', 'green') : tag('冻结'),
                        operator ? link('撤销', () => remove(g)) : '—',
                      ]),
                    ),
                    owner && on ? button('＋ 直接授权', direct, 'blue') : null,
                    owner && !props.frame
                      ? row(button('管理目录可见范围', manageObjects), button('核验审批身份', bind))
                      : null,
                  ],
          ),
        ]
      }
      function server() {
        const enabled = service.enabled
        const patch = (enabled: boolean, allowed: string[]) =>
          void save('admin/mcp-service', 'PATCH', {
            enabled,
            tools: allowed,
            version: service.version,
          })
        const toggle = () =>
          confirm('变更服务状态', '影响所有企业 MCP 用户，飞书不受影响。', '企业 MCP', () =>
            patch(!enabled, service.tools),
          )
        return [
          heading(
            'MCP 服务',
            '全公司共用一个服务地址，员工分别认证。',
            owner ? button(enabled ? '停用服务' : '启用服务', toggle) : null,
          ),
          card(
            '远程服务',
            kv({
              服务地址: endpoint,
              认证方式: '企业 LDAP · 浏览器授权',
              身份范围: '企业个人',
              审计策略: '工具调用与 SQL 分开记录',
            }),
            badge(enabled),
          ),
          card(
            '可用工具',
            table(
              '工具名称 用途 访问范围 工具开关 操作',
              tools.map((t, i) => {
                const on = service.tools.includes(t)
                return [
                  t,
                  ['发现授权对象', '查看表结构', '读取样本', '执行只读查询'][i],
                  i ? '已授权表和视图' : '本人有效权限',
                  badge(on),
                  owner
                    ? link(on ? '停用' : '启用', () =>
                        confirm('变更工具状态', '下一次工具调用生效。', t, () =>
                          patch(
                            enabled,
                            tools.filter((x) => service.tools.includes(x) !== (x === t)),
                          ),
                        ),
                      )
                    : '—',
                ]
              }),
            ),
            jump('调用审计 →', 16),
          ),
          note('工具开关只限制能力，无法扩大个人数据权限。'),
        ]
      }
      function personalHome() {
        return [
          heading(names[18]!, detailAccount(account), button('接入 MCP →', backTo(19), 'blue')),
          div(
            'cards',
            metric(
              '可读对象',
              new Set(activeGrants(account).map(objectName)).size,
              '查看权限',
              5,
              'green',
              backTo(20),
            ),
            metric('处理中申请', pending(account).length, '审批进度', 6, 'amber', backTo(21)),
            metric('SQL 请求', personalSQL.length, '近 ' + days + ' 天', 1, '', backTo(22)),
            metric('已授权设备', sessionList.length, '管理会话', 7, 'sky', backTo(23)),
          ),
          card('最近查询', sqlTable(personalSQL.slice(0, 5), true), jump('全部查询 →', 22)),
          card(
            '当前可用工具',
            service.enabled ? chips(visibleTools) : note('服务已停用'),
            jump('接入指南 →', 19),
          ),
        ]
      }
      function directory() {
        const apply = (obj: CatalogItem) => {
          const id = crypto.randomUUID()
          let reason = ''
          show('申请个人读取权限', () => [
            kv({ 申请人: responseIdentity, 对象: objectName(obj), 权限: '只读 SELECT' }),
            h('label', [
              '业务原因',
              h('textarea', {
                maxlength: 300,
                id: 'reason',
                placeholder: '说明用途与所需范围',
                onInput: (e: Event) => (reason = (e.target as HTMLTextAreaElement).value.trim()),
              }),
            ]),
            cancel('提交 OA 申请', () => {
              if (!reason) {
                alert.value = '请填写业务原因'
                return
              }
              void save(
                'me/applications',
                'POST',
                { ...target(obj), submission_key: id, reason },
                backTo(21),
              )
            }),
          ])
        }
        const rows = objects
          .filter((x) => matches([objectName(x)], query))
          .map((obj) => {
            const granted = scopeFor(obj)
            const app = pending(account).find((x) => objectName(x) === objectName(obj))
            return [
              objectName(obj),
              'SELECT',
              granted.length ? tag('可读取', 'green') : app ? progress(app) : tag('未授权'),
              granted.length
                ? link('查看权限', () =>
                    show('个人权限', () =>
                      kv({
                        对象: objectName(obj),
                        来源: granted
                          .map((g) => (g.application ? '审批授权' : '直接授权'))
                          .join('、'),
                        权限: '只读 SELECT',
                        主体: employeeLabel(account),
                      }),
                    ),
                  )
                : app
                  ? link('查看进度', () => progressView(app))
                  : link('申请权限', () => apply(obj)),
            ]
          })
        return [
          heading(
            '目录与权限',
            '仅展示允许发现的对象。可申请不代表可以读取。',
            jump('我的申请 →', 21),
          ),
          card('', [
            finder('搜索 Schema 或对象名称'),
            table('数据对象 权限类型 当前状态 操作', rows),
          ]),
        ]
      }
      function connect() {
        const index = Math.max(0, Math.min(clients.length - 1, Math.max(tab, 0)))
        const name = clients[index] || 'MCP'
        const client = connected(name)
        function authorize() {
          const frame = props.frame
          show('企业登录授权', () => [
            kv({
              认证来源: '企业 LDAP',
              当前账号: responseIdentity,
              请求客户端: name,
              授权范围: '使用本人已获准的数据工具',
            }),
            !service.enabled
              ? note('服务已停用，请联系管理员。')
              : frame
                ? [
                    frame.frame('authorize'),
                    cancel('同意授权', async () => {
                      await frame.authorization(name)
                      close()
                      await refresh()
                    }),
                  ]
                : instructions(),
          ])
        }
        const step = (i: number, title: string, desc: string) =>
          div('step', h('i', String(i)), h('div', [h('b', title), h('p', desc)]))
        return [
          heading(
            'MCP 接入',
            '使用企业目录账号登录，客户端无需保存数据库密码。',
            badge(service.enabled),
          ),
          tabs(clients, index, changeTab),
          div(
            'pair',
            card('连接 ' + name, [
              step(1, '添加远程服务', '在客户端选择远程 MCP，填写以下地址。'),
              h('pre', endpoint),
              button(
                '复制地址',
                () => {
                  void navigator.clipboard.writeText(endpoint).then(
                    () => toast('地址已复制'),
                    () => toast('请选中上方地址手动复制'),
                  )
                },
                '',
                !service.address,
              ),
              step(2, '在浏览器完成企业认证', '核对客户端名称和企业账号，仅在企业认证页面登录。'),
              button(
                client ? '重新授权' : props.frame?.frame('loginLabel') || '登录与授权',
                authorize,
                'blue',
              ),
              step(3, '验证可见对象', '调用 ' + tools[0] + '，空列表可能表示尚未授权。'),
            ]),
            card('当前身份', [
              kv({
                用户: responseIdentity,
                客户端: name,
                连接授权: stateTag(name),
                访问范围: '个人对象权限',
              }),
              chips(visibleTools),
              row(jump('查看目录 →', 20), jump('管理设备 →', 23)),
              props.frame?.frame('connection') || note('客户端授权状态与在线连接分别记录。'),
            ]),
          ),
        ]
      }
      function sessions() {
        return [
          heading('授权设备', '撤销后客户端需重新认证。'),
          card(
            '',
            table(
              '客户端 授权身份 状态 操作',
              clients.flatMap((client, i) => {
                const group = devices.filter((d) => d.client === client)
                if (!group.length)
                  return [
                    [client, employeeLabel(account), tag('未授权'), jump('前往接入', 19, '', i)],
                  ]
                return group.map((d) => {
                  const active = sessionList.includes(d)
                  const name = client + (group.length > 1 ? ' · ' + d.id.slice(0, 8) : '')
                  return [
                    name,
                    employeeLabel(account),
                    active ? tag('已授权', 'green') : tag(d.revoked_at ? '已撤销' : '已过期'),
                    active
                      ? link('撤销', () =>
                          confirm(
                            '撤销设备授权',
                            '该客户端需重新完成认证。',
                            name,
                            () => void save('me/authorizations/' + d.id, 'DELETE'),
                          ),
                        )
                      : jump('前往接入', 19, '', i),
                  ]
                })
              }),
            ),
          ),
        ]
      }
      function routing() {
        switch (pg) {
          case 0:
          case 2:
            return statistics()
          case 1:
            if (channel === 'feishu') return feishu()
            return listView()
          case 14:
            return staff()
          case 15:
            return server()
          case 16:
          case 22:
            return listView()
          case 17:
            return [
              heading('企业审批', '独立企业主体 · 飞书 OA 决定，网关核实生效'),
              card('', applicationsTable(applications)),
            ]
          case 18:
            return personalHome()
          case 19:
            return connect()
          case 20:
            return directory()
          case 21:
            return [
              heading('我的申请', '仅显示本人提交的企业数据申请', jump('申请新权限 →', 20)),
              card('', applicationsTable(mine)),
            ]
          case 23:
            return sessions()
          default:
            return legacyView()
        }
      }
      function feishu() {
        const agents = view.data.navigation?.apps.map((x) => x.name) || [
          ...new Set(legacy.map((x) => x.client)),
        ]
        const actors = view.data.navigation?.subjects.map((x) => x.name) || [
          ...new Set(legacy.map((x) => x.actor || '未知')),
        ]
        const categories = [...new Set(legacy.map((x) => x.category || '未分类'))]
        const reasons = [...new Set(legacy.map((x) => x.reason || x.error_code || '—'))]
        const people = [...new Set(legacy.map((x) => x.sender || '未知'))]
        const resources = [...new Set(legacy.flatMap((x) => x.objects || []))]
        const conversations = [...new Set(legacy.map((x) => x.chat_type || '未知'))]
        const filtered = legacy.filter((x) => {
          const fields: Record<string, [string[], string]> = {
            agent: [agents, x.client],
            subject: [actors, x.actor || '未知'],
            sender: [people, x.sender || '未知'],
            reason: [reasons, x.reason || x.error_code || '—'],
            category: [categories, x.category || '未分类'],
            chat: [conversations, x.chat_type || '未知'],
          }
          return (
            x.channel === 'feishu' &&
            matches([x.actor, x.client, x.id, obj(x), x.sender], query) &&
            (!filters.z || statusIndex(x) === Number(filters.z)) &&
            (!filters.object || x.objects?.includes(resources[Number(filters.object)]!)) &&
            Object.entries(fields).every(
              ([k, [options, v]]) => !filters[k] || options[Number(filters[k])] === v,
            )
          )
        })
        const pick = (key: string, arr: string[], label: string) =>
          choice(label, ['全部' + label, ...arr], +(filters[key] ?? -1) + 1, (n) =>
            setFields({ [key]: n ? n - 1 : null }),
          )
        return [
          channels(),
          heading(names[1]!, '应用发起请求，群聊按群授权，私聊按个人授权。', period()),
          card('', [
            div(
              'tool',
              pick('agent', agents, '执行应用'),
              pick('z', statuses, '执行状态'),
              pick('subject', actors, '授权主体'),
              h('input', {
                id: 'query',
                placeholder: '请求 ID、应用、用户或表名',
                value: query,
                onKeydown: (e: KeyboardEvent) => {
                  if (e.key === 'Enter') setFields({ q: (e.target as HTMLInputElement).value })
                },
              }),
              button(
                '查询',
                () =>
                  setFields({ q: document.querySelector<HTMLInputElement>('#query')?.value || '' }),
                'blue',
              ),
              button('清空', () => go(1, '', { channel: 'feishu' })),
            ),
            h('details', [
              h('summary', '更多筛选'),
              h('div', { class: 'tool', style: { marginTop: '10px' } }, [
                pick('sender', people, '触发用户'),
                pick('object', resources, '数据对象'),
                pick('reason', reasons, '结果原因'),
                pick('category', categories, '应用分类'),
                pick('chat', conversations, '聊天类型'),
                link('打开主线筛选 →', () => location.assign('/sql-requests')),
              ]),
            ]),
            paginate(filtered, (list) =>
              table(
                '时间 执行应用 授权主体 触发用户 状态 原因 耗时 返回行数 操作',
                list.map((x) => [
                  clock(x),
                  link(x.client, () => go(7, x.client)),
                  link(x.actor || '—', () => go(3, x.actor)),
                  link(x.sender || '—', () => setFields({ q: x.sender || '' })),
                  status(x),
                  x.reason || x.error_code || '—',
                  x.elapsed_ms + ' ms',
                  statusIndex(x) ? '—' : x.row_count,
                  link('详情 →', () => queryView(x)),
                ]),
              ),
            ),
          ]),
        ]
      }
      function legacyView(): Cell {
        const n = data.navigation
        if (!n) return note('管理数据暂不可用')
        const open = (index = pg) => location.assign(oldRoutes[index] || '/')
        const edit = (label: string, style = 'blue') => button(label, () => open(), style)
        const find = (...terms: unknown[]) => matches(terms, query)
        const title = (description: string, actions?: Cell) =>
          heading(names[pg]!, description, actions)
        const details = (name: string, values: Record<string, Cell>) =>
          show(name, () => [kv(values), button('进入管理控制台', () => open(), 'blue')])
        const subject = (id: string) =>
          link(n.subjects.find((x) => x.id === id)?.name || id, () => go(3, id))
        const active = n.permissions.filter((x) => !x.revoked_at)
        if (pg === 9 || pg === 10) {
          const renderEvents = (items: typeof events, render: (rows: typeof events) => Cell) =>
            items.length > 12 ? paginate(items, render) : render(items)
          const events = n.audit.filter(
            (a) => (pg === 9 || a.permission) && find(a.actor, a.action, a.resource),
          )
          return [
            pg === 9 ? row(link('MCP 调用审计 →', () => go(16))) : null,
            title(
              pg === 9 ? '记录管理操作与 SQL 原文读取行为。' : '追溯对象授权及规则来源的变化。',
              link(names[19 - pg], () => go(19 - pg)),
            ),
            card('', [
              finder('操作者、行为或资源'),
              renderEvents(events, (rows) =>
                table(
                  '时间 操作者 动作 资源 操作',
                  rows.map((a) => [
                    clock(a).slice(-8, -3),
                    a.actor,
                    a.action,
                    a.resource,
                    link('详情', () => {
                      const entry =
                        calls.find((x) => x.id === a.resource || x.query_id === a.resource) ||
                        logs.find((x) => x.id === a.resource)
                      show('事件详情', () => [
                        kv({
                          事件编号: a.id,
                          时间: clock(a),
                          操作者: a.actor,
                          动作: a.action,
                          资源: a.resource,
                          请求编号: a.request_id || '—',
                        }),
                        entry
                          ? link('关联请求', () =>
                              entry.id === a.resource && entry.tool
                                ? trace(entry)
                                : queryView(entry),
                            )
                          : null,
                      ])
                    }),
                  ]),
                ),
              ),
            ]),
          ]
        }
        if (pg === 3)
          return [
            title('登记身份后，仍需单独授予数据访问权限。', operator ? edit('＋ 登记主体') : null),
            tabs(['全部', '飞书群', '个人'], tab, changeTab),
            card('', [
              finder('名称或主体 ID'),
              table(
                '主体名称 类型 主体ID 有效对象 最近请求 操作',
                n.subjects
                  .filter(
                    (s) => find(s.id, s.name) && (!tab || tab === (s.kind === 'group' ? 1 : 2)),
                  )
                  .map((s) => {
                    const last = logs.find((x) => x.actor === s.name || x.actor === s.id)
                    const detail = () =>
                      details(s.name, {
                        主体ID: s.id,
                        授权对象: chips(
                          active.filter((g) => g.subject_id === s.id).map(objectName),
                        ),
                        最近请求: last ? requestLink(last) : '—',
                      })
                    return [
                      link(s.name, detail),
                      tag(s.kind === 'group' ? '群聊' : '个人'),
                      s.id,
                      s.objects,
                      last ? clock(last) : '—',
                      link('查看详情 →', detail),
                    ]
                  }),
              ),
            ]),
          ]
        if (pg === 4)
          return [
            title(
              '最近成功同步　' + (n.stamp || '—') + ' · 发现与登记均不自动授权',
              owner ? button('目录设置', () => go(12)) : null,
            ),
            card('', [
              finder('Schema 或表名'),
              table(
                '对象名称 类型 发现状态 登记状态 授权主体 近7天成功请求 操作',
                (data.catalog || objects)
                  .filter((o) => find(objectName(o)))
                  .map((o) => {
                    const name = objectName(o)
                    const people = new Set(
                      active.filter((g) => objectName(g) === name).map((g) => g.subject_id),
                    )
                    const detail = () =>
                      details(name, { 授权主体: Array.from(people, subject), 对象类型: o.kind })
                    return [
                      link(name, detail),
                      o.kind === 'view' ? '视图' : '表',
                      tag('已发现', 'green'),
                      o.generation ? tag('已登记', 'sky') : tag('未登记'),
                      people.size,
                      legacy.filter((x) => statusIndex(x) === 0 && x.objects?.includes(name))
                        .length,
                      link('查看授权', detail),
                    ]
                  }),
              ),
            ]),
          ]
        if (pg === 5) {
          const sources = n.permissions.filter((g) =>
            find(g.subject_id, n.subjects.find((x) => x.id === g.subject_id)?.name, objectName(g)),
          )
          const keys = new Map<string, (typeof sources)[number]>()
          for (const grant of sources) {
            const key = grant.subject_id + ' ' + objectName(grant)
            if (!grant.revoked_at && !keys.has(key)) keys.set(key, grant)
          }
          return [
            div(
              'tool',
              button('企业个人授权 →', () => go(14)),
            ),
            title(
              '按主体与对象汇总有效权限，可追溯每条授权来源。',
              operator ? edit(owner ? '＋ 新增授权' : '发起申请') : null,
            ),
            tabs(['有效权限', '授权来源', '正则规则'], tab, changeTab),
            card(
              '',
              tab === 2
                ? button('查看规则与预览', () => open())
                : [
                    finder('主体或对象名称'),
                    table(
                      tab ? '主体 对象 来源 状态 操作' : '授权主体 数据对象 来源 状态 操作',
                      (tab ? sources : [...keys.values()]).map((g) => {
                        const all = tab
                          ? [g]
                          : sources.filter(
                              (v) =>
                                !v.revoked_at &&
                                v.subject_id === g.subject_id &&
                                objectName(v) === objectName(g),
                            )
                        const origins = [
                          ...new Set(all.map((v) => v.origin || v.approval_id || v.id)),
                        ]
                        return [
                          subject(g.subject_id),
                          link(objectName(g), () => go(4, objectName(g))),
                          origins.flatMap((x, i) => [i ? ' ' : null, tag(x)]),
                          g.revoked_at ? tag('已撤销') : tag('有效', 'green'),
                          link('查看来源', () =>
                            show('授权来源', () => [
                              row(subject(g.subject_id), objectName(g)),
                              table(
                                '来源 操作',
                                origins.map((x) => [
                                  x,
                                  operator ? button('移除来源', () => open(), 'danger') : '只读',
                                ]),
                              ),
                              note('仅最后一个有效来源消失时，对象权限才会失效。'),
                            ]),
                          ),
                        ]
                      }),
                    ),
                  ],
            ),
          ]
        }
        if (pg === 6) {
          const states = ['全部申请', '待处理', '已同步', '已拒绝', '同步异常']
          const approvals = n.approvals.filter(
            (a) =>
              !tab ||
              [['pending', 'syncing', 'local'], ['approved'], ['rejected'], ['error']][
                tab - 1
              ]?.includes(a.status),
          )
          return [
            div(
              'tool',
              button('企业个人审批 →', () => go(17)),
            ),
            title(
              '飞书负责 OA 决定，网关同步并写入授权。',
              operator ? edit('＋ 发起个人申请') : null,
            ),
            tabs(states, tab, changeTab),
            card(
              '',
              table(
                '申请编号 主体 申请范围 来源 状态 操作',
                approvals.map((a) => {
                  const scope = a.objects.map(objectName).join('、')
                  return [
                    a.id,
                    subject(a.subject_id),
                    link(scope, () => go(4, scope)),
                    a.source || '—',
                    tag(
                      (
                        {
                          pending: '等待飞书审批',
                          approved: '已生效',
                          synced: '已生效',
                          syncing: '等待同步',
                          rejected: '已拒绝',
                          local: '本地待审批',
                          error: '同步异常',
                        } as Record<string, string>
                      )[a.status] || a.status,
                      a.status === 'pending' || a.status === 'local'
                        ? 'amber'
                        : a.status === 'approved'
                          ? 'green'
                          : a.status === 'syncing'
                            ? 'sky'
                            : 'red',
                    ),
                    link('查看进度', () =>
                      details('审批进度 · ' + a.id, { 申请范围: scope, 状态: a.status }),
                    ),
                  ]
                }),
              ),
            ),
          ]
        }
        if (pg === 7)
          return [
            title(
              '管理可信应用、调用能力与执行令牌。',
              owner
                ? row(
                    button('管理分类', () => go(13)),
                    edit('＋ 创建连接'),
                  )
                : null,
            ),
            card('', [
              finder('应用名称或 App ID'),
              table(
                '执行应用 应用分类 状态 查询能力 近7天请求 操作',
                n.apps
                  .filter((a) => find(a.name, a.id))
                  .map((a) => {
                    const detail = () =>
                      details(a.name, {
                        'App ID': a.id,
                        执行能力: chips(a.capabilities),
                        应用分类: a.category,
                      })
                    return [
                      link(a.name, detail),
                      a.category,
                      tag(a.enabled ? '启用' : '停用', a.enabled ? 'green' : ''),
                      a.capabilities.join(' · '),
                      legacy.filter((l) => l.client === a.name).length,
                      link('详情 →', detail),
                    ]
                  }),
              ),
            ]),
          ]
        if (pg === 13)
          return [
            title('分类用于统计，不影响访问权限。', edit('＋ 新建分类')),
            card(
              '',
              table(
                '分类名称 应用数 操作',
                n.categories.map((c) => {
                  const count = n.apps.filter((x) => x.category === c.name).length
                  return [
                    c.name,
                    count,
                    c.name === '未分类'
                      ? '系统默认'
                      : row(
                          link('重命名', () => open()),
                          count ? '使用中' : button('删除', () => open(), 'danger'),
                        ),
                  ]
                }),
              ),
            ),
          ]
        if (pg === 11) {
          const roles: Record<string, string> = {
            owner: '所有者',
            operator: '运营人员',
            approver: '审批人员',
            auditor: '审计人员',
          }
          return [
            title('维护已存在的目录账号及其网关角色。', edit('＋ 添加管理员')),
            card(
              '',
              table(
                '目录账号 角色 状态 操作',
                n.admins.map((x) => [
                  x.username,
                  roles[x.role],
                  tag(x.enabled ? '启用' : '停用', x.enabled ? 'green' : ''),
                  link('编辑', () => open()),
                ]),
              ),
            ),
          ]
        }
        if (pg === 12) {
          const field = (label: string, value = '') =>
            h('label', [label, h('textarea', { rows: 5, value, readonly: true })])
          return [
            title(props.frame?.settingsText || '保存后立即应用目录排除规则。'),
            tabs(['对象目录', '扩展配置'], tab, changeTab),
            tab
              ? card('扩展配置', [
                  field('JSON 对象 · 禁止填写凭据', n.settings?.extra),
                  edit('保存配置'),
                ])
              : card('Schema 排除规则', [
                  note(
                    '精确名称或前缀每行一项。生产环境保存后立即隐藏匹配项，下一次同步可能影响规则授权。',
                  ),
                  div(
                    'pair',
                    field('精确名称', n.settings?.excluded),
                    field('名称前缀', n.settings?.prefix),
                  ),
                  edit('预览影响'),
                ]),
          ]
        }
        const demo = props.frame?.sql
        const context = (label: string, items: string[], key: 'app' | 'subject') =>
          h('label', [
            label,
            choice(label, items, demo?.[key] || 0, (value) => {
              if (demo) {
                demo[key] = value
                stamp.value++
              }
            }),
          ])
        const preview = (run: boolean) => {
          if (!demo) {
            open()
            return
          }
          demo.preview(run, n, active)
          stamp.value++
        }
        void stamp.value
        return [
          title(demo?.intro || '请在联调控制台选择已核验的调用上下文。'),
          div(
            'pair',
            card('1　选择调用上下文', [
              context(
                '执行应用',
                n.apps.map((a) => a.name),
                'app',
              ),
              context(
                demo?.subjectLabel || '可信主体',
                n.subjects.map((s) => s.name),
                'subject',
              ),
              note('正式联调需可信 Agent 已核验的飞书上下文，不能手填身份替代核验。'),
              h('label', [
                demo?.sqlLabel || '只读 SQL',
                h('textarea', {
                  value: demo?.text,
                  rows: 5,
                  readonly: !demo,
                  onInput: (e: Event) => {
                    if (demo) demo.text = (e.target as HTMLTextAreaElement).value
                  },
                }),
              ]),
              row(
                button('预览请求', () => preview(false)),
                button(demo?.runLabel || '联调验证', () => preview(true), 'blue'),
              ),
            ]),
            card(
              '2　验证结果',
              demo?.result
                ? h('pre', demo.result)
                : div('empty', demo?.empty || '在联调控制台查看请求及结果。'),
            ),
          ),
        ]
      }
      if (personal && !account?.enabled)
        return [heading('账号已停用'), note('当前企业身份已停用，请联系管理员。')]
      return [
        view.complete ? null : note('记录尚未加载完整，当前统计仅覆盖已加载的数据。'),
        routing(),
      ]
    }
    function renderPage() {
      const pg = routeIndex()
      if (props.frame?.login) return props.frame.identity()
      if (pg < 0 || personal !== pg >= 18)
        return shell(personal ? 18 : 0, card('', note('当前身份没有访问此页面的权限。')))
      if (screen.value) return shell(pg, work(screen.value, pg))
      const problem = failure.value
      const code = problem?.status
      if (code === 401)
        return (
          props.frame?.identity() ||
          button('登录企业目录', () => location.assign('/api/me/login'), 'blue')
        )
      if (code === 403 && personal && problem?.message.includes('disabled'))
        return shell(pg, [heading('账号已停用'), note('当前企业身份已停用，请联系管理员。')])
      const label = !problem
        ? '正在加载记录…'
        : code === 403
          ? '当前身份没有访问此页面的权限。'
          : problem.message + '请求编号 ' + problem.id
      return shell(pg, [
        heading(names[pg]!),
        card('', [
          div('empty', label),
          row(
            problem || props.frame
              ? button(
                  code === 403
                    ? '返回工作台'
                    : problem
                      ? '重试'
                      : props.frame?.finishLabel || '刷新',
                  () => {
                    if (code === 403) go(personal ? 18 : 0)
                    void refresh()
                  },
                  'blue',
                )
              : null,
          ),
        ]),
      ])
    }
    return () => [
      renderPage(),
      h(
        'dialog',
        {
          id: 'modal',
          ref: dialog,
          class: overlay.value?.wide ? 'wide' : '',
          onClose: () => {
            if (previousScroll) {
              previousScroll.container.scrollLeft = previousScroll.left
              previousScroll = undefined
            }
            overlay.value = undefined
            alert.value = ''
          },
        },
        overlay.value
          ? [
              line(h('h2', overlay.value.title), button('关闭 ×', close, 'flat')),
              overlay.value.render(),
              h('p', { id: 'err', role: 'alert', style: { color: '#bb3344' } }, alert.value),
            ]
          : [],
      ),
      h('div', { id: 'toast', role: 'status' }, notification.value),
    ]
  },
})
