# 数据访问网关 · 管理控制台

管理后台基于 Vue 3、TypeScript、Vite、Vue Router 和 shadcn-vue。组件从 shadcn-vue CLI 2.9.0 注册表生成，源码位于 `src/components/ui/`，安装或构建时不需要重新运行组件 CLI。

## 本地启动

需要 Node.js 20.19+（或 22.12+）及 npm。从本目录执行：

```sh
npm ci
npm run dev -- --host 127.0.0.1
```

开发和预览服务器将 `/api` 代理到 `http://127.0.0.1:8000`；可通过 `GATEWAY_BACKEND_URL` 覆盖目标。使用本地 HTTP 时，后端须使用 `GATEWAY_ADMIN_ORIGIN=http://127.0.0.1:5173`（与浏览器实际访问来源完全一致）和仅限回环地址开发的 `GATEWAY_SECURE_COOKIE=false`。切换开发端口或使用 `localhost` 时，需要同时更新后端的来源配置。

生产环境使用 HTTPS：由同一来源提供 `dist/` 静态文件和 `/api/` 后端代理，非 API 的前端路由回退到 `index.html`。后端应保持安全会话 Cookie 配置并校验生产来源。前端不读取会话 Cookie；变更前从 `/api/admin/auth/me` 获取当前 CSRF 值，退出或会话失效后清理界面状态。

## 管理工作流

- 登录后默认进入 SQL 执行记录。执行与审计列表可按完整请求 ID 查询、互相跳转。审计页面也可查看权限变更记录。只提供脱敏记录，不提供 SQL 原文、查询结果、执行入口或聊天界面。
- 被授权的管理员可登记或启停飞书群，并从只读对象目录为群或个人申请授权；申请人不能审核自己的申请。群启停和对象授权是独立条件。
- 令牌元数据可查询；签发明文只在一次性弹窗中显示，关闭弹窗、离开路由或隐藏标签页时清除。不写入浏览器存储。仅在管理员主动点击复制时访问剪贴板。
- SQL、审计、权限变更和审批列表只保留摘要；打开记录详情才按 ID 向服务端读取完整记录，关闭后清除详情。所有后台角色都可读取这些列表及详情。前端按当前角色展示操作；最终身份、权限、表单和状态判定均在后端完成。列表为服务端分页，未使用未约定的列表筛选或排序参数。

## 检查

```sh
npm run format:check
npm run lint
npm run typecheck
npm test
npm run build
# 或运行全部前端门禁
npm run check
```
