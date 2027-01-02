# Gateway 维护指南 · 从业务问题定位到代码

适用于本仓库的开发者和 Agent。先读 [AGENTS.md](AGENTS.md) 的约束，再按下表选择入口。路径与当前分支不一致时，沿注册点、调用者和测试重新核实。调整边界时，同步更新本文和[工程地图](docs/architecture/modules.md)。

## 1. 先定位任务

下表后端路径相对 [backend/gateway](backend/gateway/)，前端路径相对 [frontend/src](frontend/src/)。从左到右追踪，先复现再决定改哪一层。

| 用户看到的现象或需求 | 后端起点 → 规则或存储 | 前端起点或回归关注点 |
| --- | --- | --- |
| 飞书机器人请求被拒绝 | `entrypoints/http/agent.py` → `modules/execution/agent.py::admit` → 应用范围、身份、对象授权 | `features/execution/pages/SqlRequestsPage.vue`。按请求 ID 区分认证、授权和语法错误 |
| 群内触发人或私聊跨应用权限异常 | `admin/subjects.py` → `modules/identity/feishu_sync.py`、`execution/personal_access.py` | `features/identity/`。群内触发人仅代表触发过请求的人 |
| 应用配置、令牌停用未生效 | 写入看 `admin/apps.py`、`admin/tokens.py`，执行时看 `modules/applications/agent_tokens.py` | `features/applications/`。同时测停用后的下一次请求 |
| 员工能登录但 MCP 不可用 | `enterprise/identity.py` → `enterprise/mcp.py::invoke` → `modules/execution/enterprise.py::admit_tool` | `workspaces/enterprise/`。分别核对凭证、员工、工具策略和授权版本 |
| 新增或修改 MCP 工具 | `enterprise/tools.py` 的模型、definitions、build → `enterprise/mcp.py` → 企业准入 | 核对工具列表、参数错误、禁用、拒绝审计和是否应产生 SQL |
| 已登记的表看不到或查不了 | `catalog.py`、`admin/catalog.py` → 飞书有效授权或企业可见范围 | `features/catalog/`、企业目录。分别核对登记、发现和读取 |
| 直接授权、正则规则、撤销 | `admin/permissions.py`、`admin/regex_rules.py` → `grants/service.py`、`grants/reconciliation.py` → `modules/authorization/objects.py` | `features/authorization/`。核对移除单一来源和整条撤销的不同结果 |
| 飞书 OA 已通过仍无权 | `admin/approvals.py`、`approvals/oa_approvals.py`、`approvals/regex_oa.py` → `approvals/service.py` → 授权写入及读取 | `features/approvals/`。核对冻结申请、远端终态、同步和有效授权 |
| 企业授权、申请、设备撤销 | `enterprise/access.py` → `enterprise/approvals.py` 或企业授权写入 → `enterprise/records.py` | 员工和管理员分别验证可见范围，复测撤销后的 MCP 调用 |
| SQL 方言、引用对象识别 | `execution/sql_policy.py::inspect_sql / prepare_sql` → 两条准入链 | 同时覆盖合法查询、跨表部分未授权和不允许的语句 |
| 查询慢、排队、取消、结果类型 | `modules/execution/run.py` → `entrypoints/http/disconnect.py`、`infrastructure/database/warehouse.py`、`modules/execution/serialization.py` | 核对取消、超时、截断、容量释放及审计终态 |
| 执行明细、原文、审计或统计不一致 | `admin/records.py`、`admin/dashboard.py`、`enterprise/records.py` → 对应渠道写入端 | `features/execution/`、`features/audit/`、`features/analytics/`、企业工作空间。对齐筛选和计数单位 |
| 修改全局设置或目录同步参数 | `admin/settings.py`、`admin/catalog.py` → `contracts/settings.py` 与实际读取点 | `features/settings/`。区分后台可改配置和 `config.py` 启动配置 |

## 2. 项目元模型

用一条业务规则描述需求，再把它映射到模块。每条规则要能回答六个问题。

| 维度 | 要回答的问题 | 在网关中的实例 |
| --- | --- | --- |
| 身份与上下文 | 谁发起、谁证明、按谁的权限执行？ | 触发用户、可信应用、飞书群主体可能是三个不同对象 |
| 资源与动作 | 对什么执行什么操作？ | 发现对象、查看结构、读取数据、授予权限各有边界 |
| 关系与依据 | 什么事实允许该动作？ | 主体通过有效授权关联对象，来源说明为何生效 |
| 用例与状态 | 哪个动作改变哪些事实？ | 申请、审核、同步、授权生效、撤销分别发生 |
| 执行与副作用 | 哪些步骤必须一起提交？何时允许访问外部资源？ | 准入依据与前置审计在管理事务中保存，提交后才可读业务库 |
| 证据与视图 | 失败后如何还原事件，统计按什么计数？ | 工具调用、查询记录和管理审计分别记录，页面按各自口径读取 |

**例子**　群成员通过机器人读取两张表。应用令牌证明调用方，可信会话确定群主体，发送人用于追溯。解析后两张表都要有有效授权。缺一张就拒绝，不能借用发送人的私聊权限。若用户改用企业 MCP，同一自然人需按独立员工身份重新判断。

授权有两个方向。写入侧回答「谁改变了哪些来源」，读取侧回答「此刻能否读取所有引用对象」。申请 ID、工具名、会话 ID、前端菜单可见性都不能单独证明授权。历史审计保留当时依据，当前权限重新计算。

## 3. 结构设计与运行关系

一个 FastAPI 应用内，按变化原因划分职责。协议变化留在入口，渠道差异留在身份和准入，共同的容量、执行与完成流程集中维护。现有包按职责逐步拆分，不要求每项需求都创建四层目录。

```mermaid
flowchart TD
    F["飞书 Agent HTTP"] --> FA["应用令牌、会话主体、对象权限"]
    M["远程 MCP"] --> MA["员工身份、工具策略、对象版本"]
    FA --> D["各自提交管理库准入与审计"]
    MA --> D
    D -->|拒绝或仅发现| N["返回，不执行业务 SQL"]
    D -->|准入通过且需执行| H["HTTP 绑定断开监听与延迟回调"]
    H --> R["公共执行器取得容量"]
    R --> W["业务库只读事务"]
    W --> C["渠道完成回调与审计"]
```

图中合流表示共同的执行约束。两条渠道各自维护授权证据、事务和记录格式。

### 从进程启动读到查询完成

1. [main.py](backend/gateway/main.py) 的 `create_app` 装配资源、路由、后台任务。`bootstrap/middleware.py` 处理请求边界与拒绝，`db.py` 提供服务及连接池。管理路由从 `admin/__init__.py` 追踪。新增模块先确认注册点。
2. 飞书请求从 [agent.py](backend/gateway/entrypoints/http/agent.py) 进入。可信 Agent 在网关外验证飞书事件。网关校验应用令牌、租户和会话，按群或私聊选择授权。准入看 `modules/execution/agent.py`，拒绝、发现、准入及完成记录看 `modules/audit/agent.py`。
3. 远程请求从 [mcp.py](backend/gateway/enterprise/mcp.py) 进入。`enterprise/identity.py` 处理认证，`modules/identity/enterprise.py` 提供 Principal。`admit_tool` 与 `finish_tool` 在 [enterprise.py](backend/gateway/modules/execution/enterprise.py)。只查目录的调用可以直接返回。统计工具调用看 `mcp_calls`，统计企业查询看 `enterprise_queries`，按 `call_id` 追踪关联。
4. 两个同名函数要分清。[HTTP run_admitted](backend/gateway/entrypoints/http/execution.py) 将请求断开处理和 `read_business` 包进延迟回调。[公共 run_admitted](backend/gateway/modules/execution/run.py) 管理容量、执行、错误和完成回调。拿到容量后才调用回调，由 [warehouse.py](backend/gateway/infrastructure/database/warehouse.py) 获取业务连接。核心模块不能反向导入 HTTP 路由。
5. 完成写入失败时按 `execution_outcome_pending` 及请求 ID 对账。此时业务 SQL 可能已执行，不能为了补审计重新执行。取消也要检查记录及资源释放。目录同步和就绪检测有各自路径，勿将其误作在线查询入口。

### 其他包的协作边界

- **管理与员工入口**　`auth.py`、`identity.py` 与 `admin/` 服务管理侧。`/enterprise/` 使用管理员会话，`/me` 使用员工会话，`/mcp` 校验面向指定资源的员工 Bearer。员工范围由服务端确定，不能采信页面传入的他人 ID。
- **审批与授权**　`feishu/` 封装外部调用，`approvals/` 负责飞书流程，`grants/` 维护授权来源与规则同步。企业审批有独立的 `enterprise/approvals.py`。改 OA 响应处理时同时测重复回执、非终态和不匹配的申请，均不能额外放权。
- **记录与保留**　`audit.py` 提供通用审计能力，渠道专用写入见上文。SQL 原文保留看 `execution/sql_retention.py`。原文读取独立鉴权，不向常规列表、日志或测试快照扩散令牌、绑定值、聊天内容和查询结果。
- **兼容入口**　`execution/routes.py` 和 `schemas.py` 保留历史导入。新增逻辑进入实际实现包。原有 `execution/` 仍承载 SQL 策略、个人授权和保留策略，不能整包删除。

## 4. 新增字段、类型或文件时如何归属

先问「谁定义这个字段的含义，谁会因它改变而必须修改」。类型的业务角色决定归属，Python 写法只决定实现方式。

| 需要表达的东西 | 放置位置 | 原因 |
| --- | --- | --- |
| HTTP 输入或输出 DTO | `contracts/<能力>.py` 的 Pydantic 模型，例如 `contracts/execution.py::ExecutionCreate` | 约束外部字段、校验和 OpenAPI。已有企业接口局部模型先查对应入口 |
| 工具输入与语句构造 | `enterprise/tools.py` | 工具 schema、参数解析和实际执行需一致，身份不从工具参数取 |
| 内部状态或业务决定 | 归属能力的模块，例如 `modules/execution/contracts.py::Admission` | dataclass 传递已准入的内部事实，不能从客户端直接反序列化出可信身份 |
| 只需要某个对象提供特定行为 | 消费方附近定义 Protocol，例如同文件的 `BoundQuery` | 公共执行器只需要参数能力，无需依赖具体渠道请求类 |
| 具有生命周期的业务实体 | 拥有其规则的模块，如授权来源归授权写入侧 | 用稳定标识和行为维护一致性。仅搬运字段时无需再造同名实体 |
| 持久化映射 | 现有 `models.py` 使用 SQLAlchemy，另有直接 SQL。查真实读写点和 `backend/migrations/` | DDL 与数据库权限由迁移维护。仅改 ORM 无法修改数据库，避免平行增加 SQLModel 映射 |
| 展示与筛选 | 所属 feature 或工作空间的 TS 类型和展示函数 | 格式化可以留在前端，数据权限与统计依据由服务端保证 |

同一张表的字段可以对应多种表示。以执行耗时展示为例，先检查列表响应是否已有耗时。仅改毫秒显示就改前端。若响应缺失，追到记录查询和输出契约。只有当现有记录不足以表达新事实时，才考虑采集、迁移、历史空值和兼容读取。跨层不要直接序列化整行数据库对象。

### 工具函数放在哪里

先问“这个函数改了，谁的规则发生变化”。例如，`unique_json_object` 拒绝重复键，HTTP 和 MCP 入口共用。紧凑 JSON 的 UTF-8 字节数由 `json_size` 计算。两者放在 [shared/utils/json.py](backend/gateway/shared/utils/json.py)。数据库值如何转换、超深嵌套怎样拒绝由 [执行序列化模块](backend/gateway/modules/execution/serialization.py) 决定。修改字节计算时联查业务库结果截断，不要只检查普通 ASCII。

管理页新增列表时，从 [管理端职责表](docs/architecture/modules.md#公共工具与管理端协作) 找到参数、权限和分页实现。修改写操作时同时检查角色复核与审计是否仍在同一事务中。旧导入只供兼容，新调用直接找实现。

## 5. 前端从入口追到接口

- [main.ts](frontend/src/main.ts) 选择工作空间。传统管理页从 `router.ts`、`workspaces/admin/AdminShell.vue`、`AppSidebar.vue` 追到 `features/<业务>/pages/`。专用组件和组合函数留在 feature，通用控件才放 `components/`。
- 管理页调用 `lib/api.ts`，共用请求和错误转换在 `shared/api/admin-http.ts`。加筛选项要贯通控件、路由状态、请求参数、后端过滤、分页总数和返回列表状态。
- [企业工作空间](frontend/src/workspaces/enterprise/) 的 `App.ts` 负责界面编排，`navigation.ts` 和 `use-navigation.ts` 处理导航与筛选，`widgets.ts`、`theme.css` 负责组件与样式。`api.ts` 区分管理和员工请求，`contracts.ts` 定义类型，`presentation.ts` 处理展示，`model.ts` 集中导出。
- 移动页面要检查动态导入、测试 mock、[可视化宿主](frontend/visual/host.ts) 和[逐屏报告](docs/mcp/visual.md)。纯结构改动用相同角色、视口、数据对照改动前后的截图与请求。保持筛选、返回、空态、拒绝态和详情脱敏一致。

## 6. 用验证界定改动范围

在根目录执行。首次环境准备见 [README](README.md) 和 [Makefile](Makefile)。先跑最小复现，再按影响面扩大验证。

| 改动范围 | 优先检查 |
| --- | --- |
| 入口、包迁移、执行回调 | `cd backend && uv run --locked pytest -q tests/architecture/test_boundaries.py tests/test_execution_lifecycle.py` |
| 管理页查询或隐私 | `frontend/tests/sql-request-page.test.ts`、`record-privacy.test.ts`、`sql-execution.test.ts` |
| 企业工作空间与导航 | `frontend/tests/workspaces.test.ts`，分别测管理员、本人和其他员工 |
| 后端或前端完整检查 | 根目录 `make check-backend`、`make check-frontend`，两者合并为 `make check` |
| 身份、权限、双库、审计或审批 | `make integration` 使用隔离 PostgreSQL 双库与 LDAP。验证拒绝时不访问业务库、授权撤销后下一次拒绝、终态异常不重跑 |
| 契约和持久化 | 纯迁移按[工程地图](docs/architecture/modules.md)对比前后 OpenAPI，另查 MCP 工具定义。数据库变化测试空库与旧库升级，核对历史记录和回滚条件 |

**查找真实调用点**　从仓库根目录按符号查实现、调用和测试。遇到旧路径先辨别是否只是重新导出。

```sh
git grep -nE 'run_admitted|read_business|admit_tool|finish_tool' -- backend/gateway backend/tests
git grep -nE 'resolve_grants|effective_objects|grant_objects|detach_sources' -- backend
git grep -nE 'SqlRequestsPage|useSqlRequestFilter|workspaces/enterprise' -- frontend/src frontend/tests frontend/visual
```

交接时写清变更用例、受影响渠道、保持不变的行为、验证命令与结果、未验证项。只做文档变更时核对链接、符号及差异范围。涉及运行行为时同步更新[设计说明](docs/gateway-design.md)、[企业接口索引](docs/mcp/endpoints.md)或[部署手册](docs/mcp/operations.md)中受影响的部分。
