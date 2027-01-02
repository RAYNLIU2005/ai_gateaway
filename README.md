# AI Chat SQL Gateway

AI Chat SQL Gateway 是部门内部试点使用的只读 SQL 网关。可信 Agent 直接对接飞书并验证事件来源，再使用后台签发的执行令牌提交 SQL 和可信会话。网关负责应用范围、主体授权、SQL 策略、受限执行和审计，不接收飞书事件，也不提供聊天界面。

- 群聊只按群授权，私聊只按个人授权，两类授权互不继承。
- 首期只允许单条、受限的 PostgreSQL `SELECT`。每个真实引用的表和视图都按 `schema + object_name` 检查。
- 管理库和业务库使用独立的 PostgreSQL 数据库、账号、凭据和连接池。
- SQL 原文在管理库加密保留 90 天。网关不保存聊天正文、绑定参数或查询结果行。

## 文档入口

| 需要了解的内容 | 文档 |
| --- | --- |
| 全部当前文档和真源约定 | [系统文档](docs/README.md) |
| 架构、数据流和安全边界 | [网关架构与安全边界](docs/gateway-design.md) |
| HTTP 接口、认证和错误格式 | [接口契约](docs/api.md) |
| 角色、主体、对象授权和 OA | [权限与审批](docs/permissions.md) |
| 配置、部署、迁移和故障处理 | [运维手册](docs/operations.md) |
| 检查、发布和验收 | [验收清单](docs/acceptance.md) |
| 可信 Agent 接入 | [SQL 执行 Skill](skills/sql-gateway-execution/SKILL.md) |
| 管理后台 | [前端 README](frontend/README.md) |

HTTP 请求和响应的最终契约以运行实例的 `/openapi.json` 为准。

## 本地开发

需要 Python 3.11 到 3.14、`uv`、Node.js 20.19.x 或 22.12 及以上版本、npm 和 Git。

```sh
make install
make hooks
make check
```

启动后端和前端

```sh
make serve-backend
make serve-frontend
```

前端开发服务器默认监听 `127.0.0.1:5173`，并把 `/api` 代理到 `127.0.0.1:8000`。本地配置使用回环管理源和非 Secure Cookie，完整配置项见[运维手册](docs/operations.md)。

## 集成测试

```sh
make integration
```

集成测试会在临时目录和随机回环端口启动两套 PostgreSQL 和测试 OpenLDAP，覆盖管理员登录、执行令牌、群聊与私聊授权、审批、双库角色隔离、审计故障和查询资源限制。测试结束后清理临时服务。缺少本机原生工具时，可设置 `PG_BIN`、`SLAPD` 或 `LDAP_SCHEMA_DIR`。

## Docker Compose

Compose 使用外部 PostgreSQL 和 OpenLDAP，不创建数据库、目录或测试 Agent。迁移服务成功退出后启动后端，后端通过 `/readyz` 后启动前端。数据库和证书配置写入未跟踪的 `.env`，不要把密码、密钥或证书提交到仓库。

```sh
test -e .env || install -m 600 .env.example .env
docker compose --env-file /dev/null config --quiet
docker compose --env-file /dev/null up --build -d --wait
curl --fail http://127.0.0.1:8080/readyz
```

生产发布使用 `vX.Y.Z` 标签。CI 构建并校验带版本号和提交 SHA 标签的后端、前端镜像，部署脚本快进服务器工作树并重启 Compose。详细步骤见[运维手册](docs/operations.md)。

## 管理库初始化

应用进程不会自动执行迁移。首次部署或升级时，在 `backend/` 运行

```sh
uv run --locked python -m gateway.cli migrate
uv run --locked python -m gateway.cli bootstrap-owner <LDAP用户名>
uv run --locked python -m gateway.cli register-object <schema> <object_name> table
uv run --locked python -m gateway.cli register-object <schema> <object_name> view
```

只登记已由数据负责人复核的表或视图。对象登记不等于飞书主体授权。

## Agent 接入

Agent 使用 HTTPS `Authorization: Bearer <执行令牌>` 调用以下接口

- `POST /api/sql-authorized-objects` 查询当前可信会话可见的对象
- `POST /api/sql-executions` 执行受限只读 SQL
- `POST /api/agent/approvals` 提交对象或正则的飞书 OA 申请
- `GET /api/agent/approvals/{id}` 查询自己的申请状态

`feishu_context` 必须由可信 Agent 运行时注入，模型不能填写或覆盖。网关接口不接收 `tenant_key` 或 `data_source_id`。完整请求示例见[执行接口参考](skills/sql-gateway-execution/references/execution-api.md)和[审批接口参考](skills/sql-gateway-execution/references/approvals-api.md)。

## 运行安全边界

拒绝、身份失败、对象未授权和执行前审计失败都不会触达业务库。超时、断线或 `execution_outcome_pending` 不自动重试。日志和测试输出不得包含凭证、令牌、聊天正文、SQL 原文、绑定参数或结果行。

## 企业远程 MCP 与个人工作台

管理入口 `/enterprise/` 使用原管理员会话。员工入口 `/me` 使用独立企业会话。远程 `/mcp` 仅接受指定资源的员工 Bearer，按员工、来源和对象版本核验。飞书可信上下文与群聊、个人和跨应用授权继续沿用原规则。复核 [接口索引](docs/mcp/endpoints.md)、[部署与回滚](docs/mcp/operations.md)、[验收记录](docs/mcp/acceptance.md) 和 [逐屏报告](docs/mcp/visual.md)。

[分支交付与验证索引](docs/mcp/README.md)
