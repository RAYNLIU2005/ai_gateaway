import {
  ChartColumn,
  Boxes,
  ClipboardCheck,
  Database,
  FileClock,
  KeyRound,
  LayoutDashboard,
  ListChecks,
  ShieldCheck,
  Settings2,
  UsersRound,
} from '@lucide/vue'

export const navigation = [
  {
    label: '运行监控',
    links: [
      { name: 'dashboard', label: '运行概览', icon: LayoutDashboard },
      { name: 'sql-requests', label: 'SQL 执行记录', icon: Database },
      { name: 'sql-analytics', label: 'SQL 统计分析', icon: ChartColumn },
    ],
  },
  {
    label: '访问管理',
    links: [
      { name: 'feishu-subjects', label: '群与个人', icon: UsersRound },
      { name: 'objects', label: '数据对象', icon: Boxes },
      { name: 'permissions', label: '权限管理', icon: ListChecks },
      { name: 'approvals', label: '审批中心', icon: ClipboardCheck },
    ],
  },
  {
    label: '应用接入',
    links: [
      { name: 'gateway-apps', label: '应用连接', icon: KeyRound },
      { name: 'sql-test', label: 'SQL 联调验证', icon: ListChecks, ability: 'useSqlTestConsole' },
    ],
  },
  {
    label: '审计中心',
    links: [
      { name: 'audit-events', label: '操作审计', icon: FileClock },
      { name: 'permission-history', label: '权限变更', icon: ShieldCheck },
    ],
  },
  {
    label: '系统设置',
    links: [
      { name: 'administrators', label: '管理员', icon: ShieldCheck },
      {
        name: 'catalog-settings',
        label: '全局设置',
        icon: Settings2,
        ability: 'manageCatalogSettings',
      },
    ],
  },
] as const
