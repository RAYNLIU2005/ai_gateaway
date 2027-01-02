# HTTP 接口契约

网关的精确请求和响应模型以运行实例的 `/openapi.json` 为准。Swagger UI 默认关闭，设置 `GATEWAY_SWAGGER_UI_ENABLED=true` 后访问同源 `/docs`。接口不提供跨域调用，管理 API 使用同源会话。

## 通用约定

- 所有 API 请求由网关生成 32 位十六进制 `request_id`。响应头带 `X-Request-ID`，错误体也带同一个值。
- JSON 请求必须使用 `Content-Type: application/json`。重复 JSON 键、非标准 JSON 数字、未知字段和超过大小限制的请求会被拒绝。
- 错误格式统一为 `{"error":{"code":"...","message":"...","request_id":"..."}}`。
- 管理列表使用 `{items,total,limit,offset}`。列表详情按 ID 单独读取，列表不会返回 SQL 原文或结果行。
- 接口不接收 `tenant_key` 或 `data_source_id`。租户来自 `GATEWAY_FEISHU_TENANT_KEY`，数据源标签来自 `GATEWAY_SOURCE_ID`。
- 业务数据只从 Agent 执行接口返回给本次请求的调用方。网关不把结果写入管理库或日志。

## 认证方式

### 管理 API

登录、当前会话和退出接口位于 `/api/admin/auth`。

1. `POST /api/admin/auth/login` 使用 OpenLDAP 用户名和密码，并校验 `Origin`。
2. 成功后返回管理员身份和 CSRF 值，同时设置会话 Cookie。
3. `GET /api/admin/auth/me` 读取当前会话。
4. 所有会改变状态的管理请求都需要同源 `Origin` 和 `X-CSRF-Token`。
5. `POST /api/admin/auth/logout` 使当前会话失效。

### Agent API

执行和审批接口使用 `Authorization: Bearer <执行令牌>`。令牌只能由后台签发，不能作为管理会话 Cookie 使用。网关仍会检查令牌所属应用、应用状态、能力、配置租户和可信飞书上下文。

## Agent 接口

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `POST` | `/api/sql-authorized-objects` | 查询当前已核验会话可见的已登记表和视图。只读管理库，不访问业务库 |
| `POST` | `/api/sql-executions` | 执行一条受限只读 `SELECT` |
| `POST` | `/api/agent/approvals` | 提交对象或正则的飞书 OA 申请 |
| `GET` | `/api/agent/approvals/{id}` | 使用同一有效令牌查询自己的 OA 申请 |

### SQL 执行请求

```json
{
  "sql": "SELECT id FROM pilot.orders WHERE id >= $1 ORDER BY id LIMIT 20",
  "parameters": [10],
  "feishu_context": {
    "chat_type": "group",
    "chat_id": "oc_example_group",
    "sender_open_id": "ou_example_user",
    "app_id": "cli_example_agent",
    "message_id": "om_example_message"
  }
}
```

`parameters` 可以省略。`feishu_context` 的五个字段必须由可信 Agent 运行时注入，不能由模型或浏览器填写。`chat_type=group` 时权限主体取 `chat_id`。`chat_type=p2p` 时权限主体取当前应用映射到的个人 `union_id`。

成功响应包含 `request_id`、`columns`、`rows`、`row_count` 和 `truncated`。错误响应只包含错误码、消息和请求 ID。遇到超时、断线或 `execution_outcome_pending` 时不要自动重试同一条 SQL，先按请求 ID 对账。

### 授权对象发现

请求体只包含同样的 `feishu_context`。成功响应示例

```json
{
  "request_id": "0123456789abcdef0123456789abcdef",
  "items": [
    {"schema": "pilot", "object_name": "orders", "kind": "table"}
  ]
}
```

响应是管理库中的授权快照，不代表业务对象当前仍存在，也不替代执行时的对象权限复核。审计不可用时返回 `503 audit_unavailable`，不会返回空清单。

### Agent OA 申请

请求体在 `feishu_context` 之外提供 `objects` 或 `regex` 其中之一，并提供 `reason`。申请接口返回 `202` 只表示本地申请已入队，不表示飞书已收单或权限已经生效。`oa_instance_code` 非空才表示飞书已收单。只有 `status=approved` 且网关已经写入对象授权时才可执行查询。

## 管理 API 分组

管理路由前缀统一为 `/api/admin`。下表列出当前接口族，字段和过滤参数请以 OpenAPI 为准。

| 分组 | 主要路径 | 说明 |
| --- | --- | --- |
| 管理员 | `/administrators` | 查询、添加、修改和停用管理员 |
| 网关应用 | `/gateway-apps` | 登记应用、配置分类和能力、检查飞书应用权限、签发或撤销应用令牌 |
| App 分类 | `/app-categories` | 查询、创建、重命名和删除网关应用分类 |
| 执行令牌 | `/execution-tokens` | 查询令牌元数据和撤销令牌 |
| 飞书主体 | `/feishu-subjects` | 登记、改名、刷新名称和查看跨应用个人映射 |
| 对象目录 | `/object-catalog` | 查询目录、授权明细和目录排除配置 |
| 对象授权 | `/permissions`、`/object-grants` | 查看权限、直接授权、撤销和权限变更记录。`GET /permissions` 支持 `subject_type`、`subject_search`、`status=active|revoked` 和 `source=direct|approval|regex` 筛选 |
| 审批 | `/approvals`、`/regex-approvals` | 查询审批、发起后台申请和处理历史本地单 |
| 正则授权 | `/feishu-subjects/{type}/{id}/regex-grant-rules` | 预览、保存和停用授权规则 |
| SQL 记录 | `/sql-requests` | 查询执行摘要、详情和所有者可读的 SQL 原文。列表支持 `request_id`、`app_id`、`chat_type=group|p2p` 和 `error_code` 精确筛选 |
| 审计记录 | `/audit-events` | 查询审计摘要和详情 |
| 首页统计 | `/dashboard` | 读取管理库统计、按 App 分类的 SQL 状态汇总和待审批数量 |

管理员详情接口只在拥有相应记录读取权限的会话下返回。SQL 原文需要 `owner` 角色，读取行为会写审计。所有管理列表默认服务端分页。

对象目录可按 `schema` 和 `object_name` 精确定位。权限变更列表同时传这两个参数时，只显示能通过授权记录、审批对象清单或审计事件所含授权 ID 归属至该对象的事件。

审批列表支持 `view=pending|synced|rejected|sync_error`，按网关处理状态和 OA 同步错误在分页前筛选。`GET /api/admin/regex-grant-rules` 返回跨主体的分页规则列表，使用与主体规则列表相同的管理读取权限。

SQL 请求列表的 `status=execution_error` 汇总 `failed`、`timed_out`、`cancelled`。`status=exception` 还包括 `denied`。

`POST /api/admin/gateway-apps/{app_id}/check-permissions` 需要 `owner` 会话、同源 `Origin` 和 CSRF，请求体为 `{}`。网关使用该应用已配置的凭据查询当前租户的授权状态，返回 `scopes`，每项包含 `scope_name`、`grant_status`（`1` 已授权，`2` 未授权）和可空的 `scope_type`。缺少凭据或应用未安装均返回 `409`，飞书拒绝凭据返回 `422`，上游查询失败或响应异常返回 `503`。

`GET /api/admin/app-categories` 返回分页分类记录，每项包含 `name`、`app_count` 和时间字段。读取对所有后台角色开放。`POST`、`PATCH /api/admin/app-categories/{name}` 和 `DELETE /api/admin/app-categories/{name}` 需要 `owner` 会话、同源 `Origin` 和 CSRF，并写入审计事件。系统默认分类“未分类”不能重命名或删除，仍被应用使用的分类删除时返回 `409 app_category_in_use`。网关应用创建或修改时必须选择已登记的分类。

## 探针和文档页

- `GET /healthz` 只表示进程存活，不检查数据库。
- `GET /readyz` 检查管理库连接和迁移表，不验证业务查询权限。
- `GET /openapi.json` 始终是接口契约入口。
- `GET /docs` 仅在 Swagger UI 开关启用时提供。

全局配置使用 GET 和 PATCH `/api/admin/settings`。catalog 整组替换目录规则，兼容原 object-catalog/settings。options 按键合并非敏感 JSON 配置，顶层 null 删除键，合计最多 64 KiB。扩展键仅存储，不覆盖环境变量和授权策略。

群聊触发人可通过 GET `/api/admin/feishu-subjects/group/{chat_id}/participants` 分页查看，支持 app_id、limit 和 offset。返回应用、群、Open ID、可空的 Union ID 和姓名、首次及最近一次请求时间。SQL 列表新增 sender_name，详情新增 sender_union_id，原 sender_open_id 保留。姓名及 Union ID 是请求时已知的快照，缺失时为 null。

### 控制台统计与诊断

管理端 dashboard 返回 start、end（含起点、不含终点）、median_ms、p95_ms（仅统计有耗时的请求）及 usage。应用按请求 app_id，群和个人按有令牌的会话主体，触发人按有令牌的 union_id 快照聚合，每维最多十项，未知身份不参与身份排名。对象排行按执行成功请求去重。`range` 接受 `today`、`yesterday`、`last_3_days`、`last_7_days` 和 `last_30_days`，默认 `last_7_days`。

SQL 列表支持 started_at / ended_at（带时区）、status（六种原状态、exception 表示拒绝/失败/超时/取消、admitted 表示非拒绝）、subject_key（配合 chat_type）、sender_key（union_id）、object_ref（schema.name）、category、exact_app=true（app_id 严格匹配）。列表 subject_key、subject_name 使用请求身份键和当前目录名。详情 referenced_objects 只列可从 grant_ids 还原的对象，identity_source 为 snapshot、audit 或 unknown。历史私聊仅详情可使用同请求同令牌唯一审计 union_id 补显，不计入快照筛选。

应用列表 search 按显示名或 App ID 字面包含匹配。对象及正则审批列表支持 subject_type、subject_id 和 pending=true。DELETE /api/admin/object-grants/{id}/direct-source?expected_update=时间戳 仅在直接授权与正则来源重叠时移除直接来源，204 成功、409 状态不符；重试请重新读取，禁止降级为整条撤销。

主体列表新增 active_objects（当前未撤销的授权对象数，不代表本次请求可放行）与 last_request_at（有令牌关联且能定位主体的最近请求时间）。permission-changes 支持同时指定 subject_type、subject_id，依据审计明细或关联资源定位，不按名称模糊拼接。

## 企业 API

管理入口 `/enterprise/` 使用原管理员会话。员工入口 `/me` 使用独立企业会话。远程 `/mcp` 仅接受指定资源的员工 Bearer，按员工、来源和对象版本核验。飞书可信上下文与群聊、个人和跨应用授权继续沿用原规则。复核 [接口索引](mcp/endpoints.md)、[部署与回滚](mcp/operations.md)、[验收记录](mcp/acceptance.md) 和 [逐屏报告](mcp/visual.md)。
