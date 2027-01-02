# 管理控制台

管理控制台基于 Vue 3、TypeScript、Vite、Vue Router 和 shadcn-vue。它负责管理员登录、网关应用、执行令牌、飞书主体、对象目录、授权、审批、SQL 记录和审计记录，不提供聊天界面，也不直连业务数据库。

系统架构、权限和运维说明见[系统文档](../docs/README.md)。后台操作流程见[管理后台使用说明](../docs/console.md)。网关安装、部署和配置见[运维手册](../docs/operations.md)，接口字段以运行实例的 `/openapi.json` 为准。

## 本地启动

需要 Node.js 20.19.x 或 22.12 及以上版本，以及 npm。

```sh
npm ci
npm run dev -- --host 127.0.0.1
```

开发服务器将 `/api` 代理到 `http://127.0.0.1:8000`。可用 `GATEWAY_BACKEND_URL` 覆盖目标。后端开发配置需要使用 `GATEWAY_ADMIN_ORIGIN=http://127.0.0.1:5173` 和 `GATEWAY_SECURE_COOKIE=false`。

生产环境由同源 HTTPS 入口提供静态文件和 `/api` 代理。前端不读取会话 Cookie，变更前从 `/api/admin/auth/me` 获取 CSRF 值。执行联调令牌只在 SQL 运行验证页的内存中保存，不写入浏览器存储。

## 管理工作流

- 登录后进入运行概览。SQL、审计、权限变更和审批列表只返回摘要，详情按 ID 单独读取。
- 所有者可以从 SQL 运行验证页使用专用执行令牌调用原有执行接口。令牌不会随管理会话、草稿或运行记录发送。
- 对象登记不等于授权。所有者可以直接授权对象，其他新增权限走飞书 OA。OA 单不能在后台手工决定。
- 群聊只看群授权，私聊只看个人授权。最终身份、权限和状态判定都在后端完成。

## 检查

```sh
npm run format:check
npm run lint
npm run typecheck
npm test
npm run build
npm run check
```
