import {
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
    label: '运行与审计',
    links: [
      { name: 'dashboard', label: '首页', icon: LayoutDashboard },
      { name: 'sql-test', label: 'SQL 运行验证', icon: ListChecks, ability: 'useSqlTestConsole' },
      { name: 'sql-requests', label: 'SQL 执行记录', icon: Database },
      { name: 'audit-events', label: '审计记录', icon: FileClock },
    ],
  },
  {
    label: '权限与审批',
    links: [
      { name: 'permissions', label: '权限记录', icon: ListChecks },
      { name: 'approvals', label: '审批记录', icon: ClipboardCheck },
      { name: 'feishu-subjects', label: '飞书主体管理', icon: UsersRound },
      { name: 'objects', label: '对象目录', icon: Boxes },
    ],
  },
  {
    label: '后台配置',
    links: [
      { name: 'administrators', label: '管理员管理', icon: ShieldCheck },
      {
        name: 'catalog-settings',
        label: '对象目录配置',
        icon: Settings2,
        ability: 'manageCatalogSettings',
      },
      { name: 'gateway-apps', label: '飞书应用连接', icon: KeyRound },
      {
        name: 'app-categories',
        label: 'App 分类管理',
        icon: Settings2,
        ability: 'manageAppCategories',
      },
    ],
  },
] as const
