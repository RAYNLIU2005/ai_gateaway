import { objectName } from '../src/workspaces/enterprise/model'
/** Development-only host. The production build has one entry (index.html). */
import { createApp, h } from 'vue'
import Workbench from '../src/workspaces/enterprise/App'
import { button, div, icon, tag, choice, note } from '../src/workspaces/enterprise/widgets'
import type { DemoFrame } from '../src/workspaces/enterprise/model'
import { routes } from '../src/workspaces/enterprise/navigation'
const current = new URL(location.href)
if (!['localhost', '127.0.0.1'].includes(current.hostname) || !import.meta.env.DEV)
  throw Error('Local development only')
const path = current.searchParams.get('start') || '/'
if (!routes.includes(path) && path != '/login') throw Error('Invalid route')
const fresh = current.searchParams.get('personal') === 'true'
const back = current.searchParams.get('back') === 'yes'
const role = Number(current.searchParams.get('role') || 0)
const roles = ['所有者', '运营人员', '审批人员', '审计人员', '开发者']
let selected = role
const change = (i: number) => {
  location.replace('/visual/?role=' + i + '&start=' + (i === 4 ? '/me' : '/'))
}
const brand = div('brand', icon(16, 36), 'Gateway')
const demo: DemoFrame = {
  settingsText: '仅演示本地配置保存，不执行目录扫描。',
  finishLabel: '结束演示',
  sql: {
    preview(run, n, active) {
      const app = n.apps[this.app],
        who = n.subjects[this.subject]
      if (!app || !who) return
      const stmt = this.text.trim()
      const name = stmt.match(/^select\s+\*\s+from\s+([a-z0-9_.]+)\s+limit\s+[0-9]+;?$/i)?.[1]
      const result = active.some((x) => x.subject_id === who.id && objectName(x) === name)
      this.result = run
        ? !app.enabled
          ? '应用未启用只读能力'
          : result
            ? this.successLabel
            : '主体缺少对象权限'
        : JSON.stringify({ app_id: app.id, subject: who.name, sql: stmt }, null, 2)
    },
    successLabel: '模拟核验通过',
    app: 0,
    subject: 0,
    text: 'SELECT * FROM dim.vendor LIMIT 10',
    result: '',
    intro: '离线流程演示 · 不发送请求，不连接业务库。',
    subjectLabel: '已核验的模拟主体',
    sqlLabel: '只读 SQL · 示例仅识别 SELECT * FROM 表名 LIMIT 行数',
    runLabel: '模拟执行',
    empty: '选择应用与主体后，预览请求或模拟执行。',
  },
  login: path === '/login',
  header: () => [h('span', { class: 'avatar' }, '林'), choice('切换角色', roles, role, change)],
  reset: () => location.assign('/visual/?start=/login'),
  authorization: async (client: string) => {
    await fetch('/api/me/mock-device', { method: 'POST', body: JSON.stringify({ client }) })
  },
  identity: () =>
    div(
      'login',
      h('section', { class: 'card' }, [
        brand,
        h('h1', '企业目录登录'),
        h('p', '离线演示 · 无需输入真实凭据'),
        h('label', ['演示身份', choice('identity', roles, selected, (i) => (selected = i))]),
        note(['企业目录账号　demo_user', h('br'), '登录仅切换本地视图，不连接 LDAP。']),
        button('进入控制台', () => change(selected), 'blue'),
      ]),
    ),
  frame: (part: string) => {
    if (part === 'loginLabel') return '模拟 LDAP 登录'
    if (part === 'channel') return tag('模拟数据', 'sky')
    if (part === 'footer') return button([icon(1), '原型说明与重置'], () => location.reload())
    if (part === 'connection') return note('地址仅为原型示例。此演示不会发送网络请求或收集密码。')
    if (part === 'authorize') return note('模拟已完成身份核验，不输入真实凭据。')
    return null
  },
}
history.replaceState({ enterprise: back }, '', path)
if (fresh && !path.startsWith('/me')) throw Error('Workspace mismatch')
createApp(Workbench, { frame: demo }).mount('#app')
