# 网关架构与安全边界

本文是当前系统架构、信任边界和执行流程的主文档。部署步骤见[运维手册](operations.md)，HTTP 接口见[接口契约](api.md)，授权规则见[权限与审批](permissions.md)，验收门槛见[验收清单](acceptance.md)。

## 系统定位

AI Chat SQL Gateway 是部门内部试点使用的只读 SQL 网关。可信 Agent 直接对接飞书并验证事件来源，网关接收 Agent 执行令牌、SQL 和已验证的飞书上下文，完成范围校验、SQL 策略检查、对象授权检查、执行前审计和受限查询。网关不接收飞书事件，也不提供聊天界面。

系统包含三个运行边界。

| 边界 | 责任 |
| --- | --- |
| 管理后台 | 通过 OpenLDAP 登录，管理管理员、网关应用、执行令牌、飞书主体、对象授权、审批和审计记录 |
| Agent 执行接口 | 接收可信 Agent 的执行令牌和飞书上下文，执行当前主体已获授权的只读 SQL |
| 飞书 OA 适配 | 只在服务端启用 OA 时创建和轮询飞书审批实例，不接受浏览器提交的飞书凭据 |

前端使用 Vue 3、TypeScript、Vite、Vue Router 和 shadcn-vue。后端使用 Python、FastAPI、Pydantic、psycopg 和 SQLAlchemy。数据库使用两套独立的 PostgreSQL 数据库。

## 目录结构

```text
ai-chat-gateway/
├── backend/
│   ├── gateway/
│   │   ├── main.py          # FastAPI 入口、路由和后台任务
│   │   ├── cli.py           # 迁移和运维命令
│   │   ├── admin/           # 管理 API 路由和管理会话依赖
│   │   ├── execution/       # Agent SQL 执行、对象发现和执行记录保留
│   │   ├── approvals/       # OA 申请、轮询和终态对账
│   │   ├── grants/          # 对象授权、正则匹配和授权同步
│   │   ├── feishu/          # 飞书鉴权、通讯录、群信息和 OA 客户端
│   │   ├── db.py            # 管理库与业务库连接、管理库迁移
│   │   ├── models.py        # 管理库 ORM 模型
│   │   └── schemas.py       # HTTP 请求与响应模型
│   ├── migrations/          # 管理库 SQL 迁移
│   └── tests/               # 后端单元与集成测试
├── frontend/                # 管理后台，不提供聊天界面
├── skills/                  # 可信 Agent 的接入说明
├── docs/                    # 当前系统文档
├── compose.yaml             # 本地和外部双库 Compose
└── compose.production.yaml  # 生产镜像覆盖配置
```

## 数据流

```mermaid
flowchart LR
    Admin[管理员] --> UI[管理后台]
    UI --> AdminAPI[管理 API]
    AdminAPI --> LDAP[(OpenLDAP)]
    AdminAPI --> Mgmt[(管理 PostgreSQL)]

    Feishu[飞书消息] --> Agent[可信 Agent]
    Agent -->|执行令牌 + 已验证上下文| ExecAPI[Agent API]
    ExecAPI --> Gate[认证 / 范围 / SQL / 对象授权 / 执行前审计]
    Gate -->|放行| Biz[(业务 PostgreSQL)]
    Gate --> Mgmt
    Biz -->|结果概要| Mgmt

    OA[飞书 OA] <--> OAWorker[服务端 OA 轮询]
    OAWorker <--> Mgmt
```

### 管理库和业务库

| 数据库 | 保存内容 | 连接要求 |
| --- | --- | --- |
| 管理库 | 管理员、会话、网关应用、执行令牌、飞书主体、对象目录、授权、审批、SQL 请求摘要、加密 SQL 原文和审计事件 | 独立主机或数据库名、账号、凭据和连接池。管理账号只负责管理库对象和迁移 |
| 业务库 | 经过准入检查的业务表和视图 | 独立主机或数据库名、账号、凭据和连接池。执行账号只读，只授予已审核对象的 `USAGE` 和 `SELECT` |

管理迁移只连接管理库。业务 SQL 只通过执行连接池访问业务库。执行账号不能连接管理库，管理账号不能连接业务库。两库共用一个 PostgreSQL 实例时，也必须用数据库连接权限和角色权限验证隔离，不能只依赖命名约定。

一次 SQL 请求不使用跨库事务。网关先在管理库写执行前审计，再访问业务库，最后回管理库写执行结果。执行前审计失败时不连接业务库。业务查询已经返回而结束审计失败时，网关返回 `execution_outcome_pending`，保留请求 ID 供对账，不把请求标成未执行。

## 信任边界

- 管理员登录使用 OpenLDAP 会话。管理会话不能替代 Agent 执行令牌。
- 执行接口只接受后台签发的执行令牌。令牌绑定网关应用和配置租户，应用状态和能力还要在每次请求中重新检查。
- 飞书身份由可信 Agent 验证。网关不信任模型填写的会话、用户、应用或消息标识，也不接受独立的主体 ID。
- 租户由 `GATEWAY_FEISHU_TENANT_KEY` 固定。执行、对象发现和 Agent OA 请求不接收 `tenant_key` 或 `data_source_id`。
- 浏览器联调页面只在内存中保存本次输入的执行令牌，不写入 Cookie、浏览器存储、草稿或管理会话。
- 网关不保存聊天正文、绑定参数、结果行或凭证原文。SQL 原文以 Fernet 密文在管理库保留 90 天。

## 执行准入顺序

1. 检查请求大小、JSON 唯一键和 `Content-Type`。
2. 检查执行令牌、网关应用状态、应用能力和配置租户范围。
3. 校验 `feishu_context`。群聊使用 `chat_id`，私聊使用应用内 `open_id` 映射得到的 `union_id`。
4. 解析单条 PostgreSQL 语句，只开放受支持的只读 `SELECT` 子集。无法可靠识别对象、存在写入或副作用风险时拒绝。
5. 解析 SQL 实际引用的每个表和视图，按 `schema + object_name` 逐个检查登记状态和当前主体的生效授权。
6. 在管理库写入执行前 SQL 记录、命中授权、策略版本和放行决定。持久化失败时不访问业务库。
7. 以只读事务访问业务库，使用数据库语句超时、每进程并发上限、最大返回行数和最大结果字节数。
8. 回管理库写入结果概要、对象使用次数和完成审计。结果行不进入管理库。

群聊只看群授权，私聊只看个人授权。两类授权不互相继承。审批 ID 不能绕过对象权限检查，待批、拒绝、过期和撤销的授权都不参与放行。

## SQL 能力边界

首期只允许一条受限 `SELECT`。业务对象必须使用 schema 限定名。连接、子查询和 CTE 中的每个真实对象都要检查。仅有视图授权时不能直接查询底表。查询不会隐式读取继承子表或分区。

执行接口提供两个受限元数据视图。

| 视图 | 可见字段 |
| --- | --- |
| `information_schema.tables` | `table_schema`、`table_name`、`table_type` |
| `information_schema.columns` | `table_schema`、`table_name`、`column_name`、`ordinal_position`、`data_type`、`is_nullable` |

元数据结果只包含当前主体已登记且已授权的对象。其他系统目录、列默认表达式和未授权对象不会通过执行接口暴露。

首期不提供写操作、DDL、锁定查询、外部访问、自动重试、自动幂等对账、模型代理或独立的 MCP 执行路径。需要行级隔离的数据只能通过已验证的受限视图或数据库策略开放，不能依赖网关改写 SQL。

## 后台与执行模块边界

- `backend/gateway/admin/` 提供管理 API、管理会话依赖、角色检查和管理库事务。
- `backend/gateway/execution/` 保留 SQL 策略、应用范围、主体解析和历史路由导出。两条渠道的准入与共享执行位于 `modules/execution/`，只读执行适配器位于 `infrastructure/database/`。详见[工程地图](architecture/modules.md)。
- `backend/gateway/approvals/` 提供 Agent OA 接口，负责对象与正则授权的 OA 提单、轮询和终态对账。
- `backend/gateway/grants/` 维护管理库中的对象授权，按目录快照同步正则规则命中的对象。
- `backend/gateway/feishu/` 封装飞书凭据和 API 调用，并同步群聊主体与跨应用个人映射。
- `backend/gateway/catalog.py` 读取业务库的对象元数据并写入管理库快照。
- `backend/migrations/` 是管理库结构的唯一变更入口。应用启动不会自动执行迁移。

任何拒绝路径都不能触达业务库。后台页面隐藏按钮只改善使用体验，服务端仍是最终身份和权限判定点。
