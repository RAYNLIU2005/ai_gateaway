# AI Chat SQL Gateway

一个用于部门内部试点的只读 SQL 网关。外部 Agent 验证飞书身份，再提交 SQL 和可信会话；网关认证 Agent 并校验范围，不接收飞书事件；只有启用 OA 时，网关才主动调用飞书审批接口。管理后台使用 shadcn-vue，后端使用 FastAPI，业务库和管理库分别使用 PostgreSQL。

- **群聊**按群授权，**私聊**按个人授权；两者互不兜底。
- 首期仅允许 PostgreSQL 单条、受限 `SELECT`。所有真实引用须带 schema，且逐个匹配 `schema + 对象名`；直接查询不隐式读取继承子表或分区。
- 所有者可从对象目录批量直接授权选中的表或视图（未登记项须先复核），也可使用审批流程；两者均不按单条 SQL 审批。撤销后后续请求立即失去权限。
- 网关在管理库加密保留 SQL 原文 90 天，仅所有者可查看，每次读取均审计。不保存绑定参数、聊天正文和结果行。SQL 记录提供结构指纹、对象授权 ID 和执行结果概要。数据库及其他部署组件的日志也必须按下文验收。

## 文档导航

| 要做什么 | 从这里开始 |
| --- | --- |
| 本地运行、测试或部署网关 | [安装和验证](#安装和验证) · [Docker Compose 部署](#docker-compose-部署外部双库) · [部门试点配置](#部门试点配置) |
| 接入可信 Agent | [Agent 调用契约](#agent-调用契约) · [执行参考](skills/sql-gateway-execution/references/execution-api.md) · [审批参考](skills/sql-gateway-execution/references/approvals-api.md) |
| 开发管理后台或执行联调 | [管理控制台](frontend/README.md) · [SQL 运行验证](#sql-运行验证) |
| 核对架构、权限与验收 | [网关设计](docs/gateway-design.md) · [仓库工程约束](AGENTS.md) |
| 回看当时的设计决策和实施计划 | [历史文档](docs/superpowers/README.md) |

运行实例的 HTTP 契约以其 `/openapi.json` 为准；[API 文档](#api-文档)说明如何浏览。

## 安装和验证

需要 Python 3.12、`uv`、Node.js 22（22.12+）、npm 和 Git：

```sh
make install
make hooks
make check
```

`make check` 运行前后端格式、静态分析、类型检查、单元测试和前端生产构建。`make hooks` 给当前仓库安装提交检查；提交信息使用 `type(scope): subject`。每个独立模块检查通过后即可本地提交，无需等待整体完成；不自动推送。

### GitLab CI/CD

合并请求沿用共享的提交邮箱和提交格式检查。推送 `vX.Y.Z` 版本标签时，`build-backend` 和 `build-frontend` 使用 Buildx 构建 `linux/amd64` 镜像并推送至 Harbor。镜像路径固定为 `${DOCKER_REGISTRY_SERVER}/default/ai-chat-gateway/backend` 和 `${DOCKER_REGISTRY_SERVER}/default/ai-chat-gateway/frontend`，版本标签使用完整的 `vX.Y.Z`。构建任务会重新拉取版本标签并校验 `org.opencontainers.image.version` 与 `org.opencontainers.image.revision`，再将带版本号的镜像引用传给部署任务。

生产发布由 `vX.Y.Z` 标签触发。合并到 `master` 后，在合并后的提交上打标签并推送。标签流水线构建成功后，`deploy-gateway-production` 通过 `gl.mom` Runner SSH 登录服务器，校验标签指向本次构建提交、该提交已进入默认分支，然后快进更新干净的服务器工作树 `/opt/docker-compose/ai-chat-gateway`。部署任务先把 `GATEWAY_IMAGE_VERSION`、`GATEWAY_RELEASE_COMMIT`、`GATEWAY_BACKEND_IMAGE` 和 `GATEWAY_FRONTEND_IMAGE` 写入服务器 `.env`，再拉取镜像并校验镜像标签，最后执行 Compose 重启。迁移和后端共用同一个版本的后端镜像，Compose 等管理库迁移和后端就绪后启动前端，发布任务最后验证正式 HTTPS `/readyz` 返回 `200`。生产任务串行执行。

启用 GitLab CD 前需要以下配置。

- `gl.mom` 构建 Runner 需支持特权 Docker-in-Docker。配置受保护的 `DOCKER_REGISTRY_SERVER`（Harbor 主机名）、`DOCKER_REGISTRY_USER` 和 `DOCKER_REGISTRY_PASSWORD`，授予网关镜像仓库推送权限。
- 配置受保护的 `SSH_PRIVATE_KEY`（文本变量）和 `SSH_KNOWN_HOSTS`（文件变量，写入经核对的 SSH 主机公钥）。限制 GitLab `production` 环境的部署权限。
- 在服务器的发布账号下为默认分支工作树配置 Git 只读凭证，并使用只读凭证登录同一 Harbor。按下节配置服务器上的 `.env` 和证书，HTTPS 反代转发至 `127.0.0.1:8010`。

遇到不兼容迁移，先停旧后端并备份管理库，再触发发布。生产任务叠加 [`compose.production.yaml`](compose.production.yaml)，本地从源码构建按下节操作。

### 真实测试服务

使用真实测试服务验收（不会访问现有数据库或企业 LDAP）：

```sh
# macOS 示例：安装目标版本的 PostgreSQL 和 OpenLDAP，不需要启动常驻服务
make integration
```

测试启动器在临时目录、随机回环端口启动两套数据库和生成测试 CA 的 OpenLDAP，结束后清理。原生二进制未在 PATH 时可设置 `PG_BIN`、`SLAPD`、`LDAP_SCHEMA_DIR`。覆盖管理登录、令牌、权限审批、群聊/私聊隔离、拒绝审计、双库角色隔离和查询资源限制。该链路用模拟 Agent 请求；真实飞书消息映射由试点 Agent 维护人联调。部署或升级前，用 `PG_BIN` 指向目标版本的二进制目录运行 `make integration`；如果两库版本不同，两个目标版本都应验证，并在目标部署组合上验证迁移、执行与权限边界。

## Docker Compose 部署（外部双库）

Compose 不创建 PostgreSQL、LDAP 或测试 Agent。两个数据库必须提前配置，管理库与业务库使用**不同库名、不同账号**，业务账号只读。`docker compose up` 先运行一次性 `migration` 服务，迁移成功后才启动本次待启动的 `backend`；后端通过 `/readyz` 健康检查后才启动 `frontend`（Nginx）。Docker 自动重启单个容器不会重跑迁移。首次 LDAP Owner 仍需单独初始化。

1. 使用支持 `env_file.format: raw` 的 Docker Compose（2.30.0 或更高版本）。本地开发和 Compose 共用 [`.env.example`](.env.example)。首次在仓库根目录执行 `test -e .env || install -m 600 .env.example .env`，然后编辑未纳入 Git 的 `.env`。Compose 按字面读取：每行 `KEY=value`，不要给值再加引号，也不要用 `source` 加载。若已有旧版 `.env.compose`，可用 `GATEWAY_RUNTIME_ENV_FILE=.env.compose` 暂时沿用，不必覆盖现有 `.env`。
2. 分别填写 `GATEWAY_MANAGEMENT_DB_` 和 `GATEWAY_EXECUTION_DB_` 下的 `HOST`（IP 或域名）、`PORT`（默认 `5432`）、`NAME`、`USER`、`PASSWORD`。`HOST` 必须是从容器可达的地址，容器里的 `127.0.0.1` 不指向宿主机。旧配置使用 DSN 时，升级前须改为这些拆分字段，并从 `.env` 删除旧的 DSN 项。
3. 拆分字段默认 `SSLMODE=verify-full`。将 PostgreSQL CA 放入 `deploy/certs/`，按库设置 `SSLROOTCERT` 为 `/run/gateway-certs/` 下的证书路径。使用 IP 时证书必须与 IP 匹配。LDAP 使用私有 CA 时也将 CA 放在同一目录，并设置 `GATEWAY_LDAP_CA_FILE`。如需改用其他证书目录，设置 `GATEWAY_CERT_DIR`；证书需允许容器内非特权用户读取，容器只读挂载该目录，不要放入私钥。
4. 配置 `GATEWAY_ADMIN_ORIGIN` 为实际 HTTPS 源，保留 `GATEWAY_SECURE_COOKIE=true`。默认仅发布宿主机 `127.0.0.1:8080`，可通过 `GATEWAY_HTTP_PORT` 更改；宿主机 HTTPS 反代转发到此入口，前端页面和 `/api` 同源。后端不发布端口，也不信任转发的客户端 IP，因此该部署的登录 IP 限流由所有经同一 Nginx 实例进入的客户端共享。

5. `migration` 和 `backend` 共用 `.env` 中的 `GATEWAY_MANAGEMENT_DB_*`，不需要独立迁移凭证。管理库账号必须拥有网关管理对象，并只在管理库的目标 schema 获得 `USAGE` 与 `CREATE`；不得连接业务库。将 `.env` 权限设为 `600`，不要提交或输出文件内容。

```sh
# 不用 .env 做 Compose 变量插值；服务仍通过 env_file 按字面读取配置。
docker compose --env-file /dev/null config --quiet
docker compose --env-file /dev/null up --build -d --wait
curl --fail http://127.0.0.1:8080/readyz
```

如果迁移失败，查看 `docker compose --env-file /dev/null logs migration`，修正配置后重新 `up`。该门禁不会主动停止已经在运行的旧容器；不兼容升级需按下节先停旧后端并备份管理库。首次部署可通过 `docker compose --env-file /dev/null run --rm --no-deps migration python -m gateway.cli bootstrap-owner <LDAP用户名>` 初始化 Owner（将占位符换成实际用户名）。

网关管理表所在的 schema 由 `GATEWAY_MANAGEMENT_DB_SCHEMA` 指定（未设置时为 `public`）。迁移、管理 CLI 和后端必须使用相同的值。**已有 `gateway` schema 的部署（含本地）升级前显式设为 `gateway`**；修改配置不会搬迁数据，迁移发现已有旧 `gateway` 迁移记录时会拒绝在另一个空 schema 中初始化。新部署使用 `public` 时，应只允许可信角色在管理库的 `public` 建对象。迁移不修改无关对象或 `public` schema 的 ACL，不连接业务执行库，也不以业务库的 `CONNECT` 授权作为启动条件。

`/readyz` 检查管理库连接和迁移表，不验证业务查询权限；上线前仍须按下节验证真实双库权限。不要把展开后的 Compose 配置、数据库密码或应用密钥输出到日志。

## 部门试点配置

1. 建立**不同数据库、不同角色、不同连接池**。管理库账号是网关管理对象的所有者；业务库需要独立的只读执行账号。业务账号不授予 `TEMP`、写操作或管理库连接权限，仅授予测试对象所需的 `USAGE`/`SELECT`。同一实例也须显式撤销两库面向 `PUBLIC` 的连接权并分别授权。生产连接请配置 PostgreSQL TLS 证书校验。
2. 由数据负责人核对候选对象和实际暴露数据。只登记明确批准的表/视图，不开放系统或外部表、未经复核的视图、需要但尚未实现行级隔离的对象。需要完整分区数据时登记经复核的业务视图；评估视图依赖、扩展和自定义类型或转换。执行库的对象定义及行为必须可信。对象定义变更前撤销相关授权并安排复核。SQL 语法检查**不能替代**业务库权限和这一步评审。
3. 按 [.env.example](.env.example) 设置环境变量。`GATEWAY_FEISHU_TENANT_KEY` 必填，即使不启用 OA。升级前确认该值与管理库绑定、既有授权和令牌，以及可信 Agent 的预期租户一致。LDAP 需要只读查找账号，能查询登录属性和 `entryUUID`。默认使用校验证书的 LDAPS 或强制 StartTLS；明文例外见下节。管理账号权限仅适用于管理库；它可修改自身拥有的管理表（含审计表），因此管理审计不以数据库防篡改为保证。生产配置使用 HTTPS 管理后台源及 Secure Cookie。
4. 在项目根目录加载配置后，显式执行管理库初始化（将示例用户名、对象替换成已审核测试值）：

   ```sh
   cd backend
   uv run --locked python -m gateway.cli migrate
   uv run --locked python -m gateway.cli bootstrap-owner pilot-owner
   uv run --locked python -m gateway.cli register-object pilot orders table
   uv run --locked python -m gateway.cli register-object pilot order_summary view
   cd ..
   ```

   升级时删除 `.env` 中已废弃的迁移专用用户名和密码。可在受控部署时登记对象；所有者也可在飞书主体直接授权时确认已复核，将所选候选表或视图一并登记。后台不能登记任意表，也不会修改业务库。网关后端进程自身不会迁移任何数据库；Compose 通过独立的一次性服务执行管理库迁移。

   **SQL 原文留存升级**：发布前配置必填的 `GATEWAY_SQL_ORIGINAL_KEY`，用上述命令应用管理库迁移 `014_sql_execution_records`，然后发布新版前后端。旧记录不回填。
   **已有部署升级**：如果网关对象由旧迁移账号拥有，先停旧后端并备份管理库，由 DBA 仅转移所选 schema 中网关表、视图、序列和函数的所有权，并确认管理账号有该 schema 的 `USAGE`、`CREATE`；不要转移同库其他应用的对象。随后用新版执行迁移并验证 `/readyz`。本地已有分离角色数据库也需进行相同处理。

   **单租户迁移**：停掉旧版本的所有后端实例，备份管理库，确认 `GATEWAY_FEISHU_TENANT_KEY` 后运行 `migrate`，再启动新版本。迁移将管理库绑定到该租户，移除 `object_grants.tenant_key` 和 `execution_tokens.tenant_key`。同租户授权与令牌的 ID 和状态不变，现有令牌无需重新签发。任何其他租户的授权或令牌（包括已撤销或过期记录）都会使迁移整体回滚，不会自动删除或重新归属。迁移后不能只改环境变量就切换租户；不同租户必须使用独立管理库。
   **飞书主体迁移**：升级时先停止旧网关并备份管理库，运行管理库迁移，再一起发布新版前后端。旧 `/api/admin/groups` 被 `/api/admin/feishu-subjects` 替代，SQL 执行接口不变。迁移把原停用群或未登记群的旧授权标记为撤销并保留审计；如需恢复，重新授权。回退旧版必须配套恢复迁移前的管理库备份。
   **直接授权升级**：发布前运行同一管理库迁移命令，应用 `011_direct_object_grants`、`012_direct_grant_catalog` 和 `028_shared_object_grants`。直接授权记录可无审批 ID；`028_shared_object_grants` 会合并同一主体和对象的重复有效授权，并移除直接授权的应用范围。旧版 API 不能读取这类记录，回退前需按版本兼容要求恢复备份。
   **对象下线**：应用管理库迁移 `013_revoke_unregistered_object_grants` 后，受控移除管理库中的对象登记会在同一事务撤销该对象的所有群和个人授权，保留历史和审计。迁移也撤销已无登记的旧授权。重新登记不会恢复旧授权；目录同步、发现快照缺失和筛选不触发撤权。
   **记录更新时间**：先应用管理库迁移 `016_record_updated_at` 和 `017_enforce_record_updated_at`，再发布后端和前端。可变记录的接口新增只读 `updated_at`（带时区，由数据库维护，历史记录在首次实际变更前为 `null`）；前端以北京时间展示。原申请、决定、撤销和完成时间的含义不变。
   **飞书主体创建时间与检索**：发布新版前后端前，在 `017_enforce_record_updated_at` 之后应用管理库迁移 `018_feishu_subject_created_at`。页面的创建时间指网关登记时间，旧主体仅从匹配的登记审计回填，没有登记审计时显示 `—`；不改变原更新时间。可按名称或飞书主体 ID 搜索，并与主体类型一起筛选。
5. 开发环境设 `GATEWAY_ADMIN_ORIGIN=http://127.0.0.1:5173` 和 `GATEWAY_SECURE_COOKIE=false`（只允许回环）。在两个终端加载同一开发环境后分别运行 `make serve-backend` 和 `make serve-frontend`。访问 `http://127.0.0.1:5173`；Vite 将 `/api` 转给本地后端。生产应在同源 HTTPS 入口服务 `frontend/dist` 和 `/api`，仅信任配置好的反代，限制头、请求体和请求读取时间，并关闭不受控跨源访问。
6. Owner 登录后按需登记其他 OpenLDAP 管理员。在「飞书主体管理」用主体类型、飞书主体 ID 和名称登记测试群与个人。由 Owner 签发 Agent 令牌并交给 Agent 服务端的安全配置。Owner 可在该主体旁选择「对象授权」，按 Schema 精确筛选或按关键词搜索（可组合），调整列宽和每页条数（10、20、50 或 100 条），并跨页勾选表或视图。表头可全选当前页的可授权对象，超过每批 50 项的上限时只补足剩余名额。未登记项需确认已复核，保存时只登记所选未登记项并立即授权，无需审批；至少存在一个有效执行令牌时才允许提交。外部表、分区父表、物化视图以及不符合执行侧标识符规则的对象可见但不可选。也可按下文启用飞书 OA，提交对象权限申请。私聊不能沿用群权限；同一主体和对象的直接或审批授权在所有执行应用间共享。主体行的「已授权对象」显示有效授权（含审批与直接授权），不再选择或展示对象授权应用。所有者和操作员可逐条移除授权，也可勾选或全选当前页的授权，点击「批量移除」并确认；只有所选授权会从有效列表消失，历史记录保留。审批员和审计员只能查看。「对象授权」弹窗只按主体标记已授权项，可筛选全部、未授权或已授权，已授权项不会重复勾选。

在「已授权对象」弹窗可输入 Schema、对象名或 `Schema.对象名` 的一部分搜索。搜索不区分大小写，匹配当前主体所有页的有效授权；点击「清除搜索」返回完整列表。

| 角色 | 首期能力 |
| --- | --- |
| `owner` | 管理员与令牌管理；飞书主体登记和改名、批量直接授权、授权申请及单条/批量撤销、审批他人的历史本地单；查看记录和 SQL 原文。 |
| `operator` | 飞书主体登记和改名、授权申请及单条/批量撤销、查看记录。 |
| `approver` | 审批他人的历史本地单、查看记录。 |
| `auditor` | 查看记录，不执行管理变更。 |

SQL、审计、权限变更和审批列表只返回摘要；点击后再通过详情接口读取相关飞书标识、审计内容与审批说明。试点的四个角色均属于获准查看记录的管理人员。

本地停用或角色变更撤销该管理员已有会话。现有会话不实时查询 OpenLDAP 目录状态；有立即撤权要求时应在网关停用账号。定期在运行环境通过 `uv run --locked python -m gateway.cli cleanup-sessions` 清理过期会话和登录限流记录（在 `backend/` 运行）。

### 首页统计

登录后默认打开「首页」。可选今天、昨天、最近 7 天（默认）或最近 30 天，按香港时间（UTC+8）的自然日统计；最近 7 天和 30 天均包含今天。今天、昨天按小时显示趋势，其他范围按天；成功率以全部已结束请求为分母（含拒绝，不含执行中）。待审批数是当前配置租户的积压，不随时间选择变化。

对象请求排行按 `schema.对象名` 展示已放行请求量前 10 名。每条请求对每个对象只计一次，引用多个表或视图则分别计数；拒绝请求只纳入总览，不进对象排行。四个管理角色均可查看，统计只读取管理库。

### SQL 原文留存与结果概要

- 「SQL 执行记录」详情显示实际返回行数、列数、是否截断和耗时；失败记录显示状态和错误码，不保存任何结果值。所有者可单独点击「查看 SQL 原文」，该操作记入关联请求的审计，不提供导出。
- 在 `backend/` 执行 `uv run --locked python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'` 生成密钥，直接通过受控渠道保存，不复制到仓库、日志或命令参数。所有网关实例通过保密配置注入同一个 `GATEWAY_SQL_ORIGINAL_KEY`，密钥与管理库及其备份分开保存。不要直接替换仍在使用的密钥：使用不同密钥会使旧原文无法解密。提交 SQL 时不要将凭证放入字面量或注释；需绑定的业务值应使用参数。
- 原文自执行记录创建起满 90 天即不可读；后端启动时和每 5 分钟清理管理库过期密文，原执行记录、概要及审计仍保留。监控 `SQL original retention cleanup failed`。备份和 WAL 不受在线删除任务控制，应单独设定保留周期、限制读取并在恢复上线前清理已过期密文。

### 对象目录定时同步

现有部署升级时先用管理库账号运行 `uv run --locked python -m gateway.cli migrate`，再启动新版本。后端启动时检查是否需要同步，其后默认每 900 秒扫描一次；通过 `GATEWAY_CATALOG_SYNC_INTERVAL_SECONDS`（1–86400 秒）配置，多实例应使用相同间隔。扫描复用业务库只读账号，但使用独立的短连接，只读取非系统 Schema 下的表、分区表、外部表、视图和物化视图的名称及类型，不读业务数据。管理库协调同一轮只由一个进程扫描。

「对象目录」支持按完整 Schema 精确筛选和按关键词检索（可组合），在服务端先检索再分页。对象目录读取管理库快照，并显示最近一次成功同步时间。失败时保留上次成功结果；已登记对象若从快照中消失，会标记为未发现。自动发现不等于登记，逐对象审批表单仍只展示已登记的对象。同步本身不授权；只有下述所有者直接保存或获 OA 批准的正则规则才会在成功扫描后登记和授权匹配对象。外部表等不支持的对象不会通过规则开放。

在目录中点击「查看授权」可按个人或群查看授权主体和应用。默认只列出有效网关授权，勾选后也可查看未生效和已撤销的记录。群和个人都显示主体目录中的名称及飞书 ID。对象的发现状态独立于授权状态；显示「有效」不保证对象当前可以执行查询。

「后台配置 → 对象目录配置」仅对 `owner` 开放。新安装和升级默认排除 Schema `public`、`staging`，以及以 `dev_` 开头的 Schema；名称和前缀均区分大小写，按字面匹配，留空可停用某类规则。保存后立即从目录列表和该目录的授权明细隐藏命中项，后台在下一次调度检查时按新规则同步，无需重启。取消排除后，未登记的对象需等成功同步才会重新显示。排除规则限制新建的直接授权，并在下一次成功扫描时撤掉独由正则规则支撑的权限；不撤销已有人工或逐对象 OA 授权。变更记录在「审计记录」。

### 飞书主体的正则授权

1. 先迁移管理库（`034_subject_regex_grants` 引入主体级规则），再配置 `GATEWAY_REGEX_GRANT_SCHEMAS`（逗号分隔、精确 Schema 名，默认空）。只加入由受控角色维护对象的 Schema。所有实例使用相同名单；规则不修改业务库 PostgreSQL ACL。
2. **直接配置**：所有者在「飞书主体管理 → 正则授权」选择 Schema、填写正则并预览，无需选择应用。规则归属于当前飞书主体；保存仍要求至少一个有效执行令牌。保存、修改和恢复排除不走 OA，但写入审计。已有应用级规则和排除原样保留，已有排除也会继承到主体级规则。解除排除只影响当前规则范围。只有可用的成功目录快照才能补齐已有对象；后续每轮成功扫描持续对账，失败保留现状。
3. **提交申请**：开启现有飞书 OA 并设置 `GATEWAY_REGEX_GRANT_OA_ENABLED=true`。从「审批记录 → 发起授权申请 → 按正则」预览并提交，或由可信 Agent 提交。两者复用普通对象申请的 OA 定义和表单，但正则申请在「审批记录 → 按正则」单独展示。表单冻结申请范围和代提人，明确覆盖当前及未来匹配对象；OA 核验通过后才补授。后台个人从已登记的 `union_id` 反查当前 OA 应用的 `open_id` 作为代提人，群组从同应用、租户和群最近一次合格成功 Agent SQL 请求取代提人；无合格记录则不创建后台群申请。Agent 直接使用已核验的发送人，无需查询历史或通讯录。切换 OA 定义前应先处理旧定义下的待审批记录。
4. 表达式区分大小写，覆盖完整对象名，限制 256 字符，不支持反向引用、前后断言和内联选项，例如 `^sales_2026_[0-9]{2}$`。停用规则可撤掉该规则的来源；重叠规则与人工授权不受影响。

排查时区分「OA 待批」「已批待同步」「目录同步失败」。扫描失败时查看最近成功时间；若时间未更新且管理存储错误日志重复出现，检查管理库和审计表，修复后扫描会重试。由于授权标识仍是 `schema + 对象名`，不要在启用 Schema 中把不应开放的数据替换到同名对象；应先停用规则或排除对象再调整。

### 本机测试直连明文 OpenLDAP（不使用证书）

仅在明确允许明文 Bind 的受控测试环境中设置：

```dotenv
GATEWAY_ADMIN_ORIGIN=http://127.0.0.1:5173
GATEWAY_SECURE_COOKIE=false
GATEWAY_LDAP_URI=ldap://ldap.example.invalid:389
GATEWAY_LDAP_ALLOW_PLAINTEXT=true
```

保持前后端只监听回环地址，不对外代理。将目录地址、Base DN 和只读查询账号配置写入本机未跟踪的 `.env`，无需填写 `GATEWAY_LDAP_CA_FILE`。此模式不使用 LDAPS 或 StartTLS，查询账号和登录用户的 Bind 密码均不加密；来源 IP 白名单不能替代链路加密。关闭该开关或不设置它时，`ldap://` 仍强制 StartTLS，且失败不会降级。生产不得启用这个开发开关。

### 正式环境 LDAP 明文例外

仅在明确接受风险且网关与目录之间是受控网络时，将 `GATEWAY_LDAP_URI` 配为 `ldap://`，并显式设置 `GATEWAY_LDAP_ALLOW_PLAINTEXT_PRODUCTION=true`。开发开关保持关闭；后台管理源仍必须使用 HTTPS，`GATEWAY_SECURE_COOKIE=true`。该例外默认关闭，不使用证书或 StartTLS，服务账号和登录用户的凭证均以明文传输；服务启动日志会告警。恢复 TLS 后应关闭该开关。

## API 文档

Swagger UI 默认关闭。需要浏览接口时，可在后端环境中设置 `GATEWAY_SWAGGER_UI_ENABLED=true`，重启后访问 `/docs`。页面使用同源的 `/openapi.json` 和本地静态资源，不提供「Try it out」，也不持久化授权信息。`make install` 会安装锁定的资源；如果仅安装了 Python 依赖，请从仓库根目录执行 `npm ci --prefix backend/swagger --ignore-scripts`。不需要文档页的部署可以不安装这组资源；对公网部署建议保留默认关闭状态。

## SQL 运行验证

所有者登录后，从「运行与审计 → SQL 运行验证」填写 SQL、可选绑定参数和飞书会话字段。联调操作者只能使用可信 Agent 已核验的飞书事件值；页面不向飞书查询，也不能验证手填身份。群聊仍按群授权，私聊按发起用户授权。

1. 在「实际执行」输入后台签发的 Agent 执行令牌，推荐使用有效期为 1 天、与所测应用匹配的专用令牌；只在 HTTPS 或本机回环页面使用。点击「实际执行 SQL」直接调用同源 `POST /api/sql-executions`。令牌仅临时保留在当前页面内存中，连续执行无需重填；切换标签页、刷新、离开页面或管理会话变更时清除。令牌只通过执行请求的 `Authorization` 头发送，不随管理会话 Cookie、草稿或运行记录传递。联调结束后撤销专用令牌。
2. 执行走现有业务 PostgreSQL 连接、只读规则、对象授权和审计，无需新增数据库配置。成功显示服务器返回的列、行和截断状态；失败显示错误码及可用的请求 ID。请求 ID 自动填入运行记录查询，可核对状态、耗时和审计。超时、未知结果或断线时不要自动重跑。
3. 「生成完整联调请求」和「仅生成 SQL 草稿」仍只做格式校验与预览，不发送请求。真实飞书生产流量仍由 Agent 自己绑定上下文并执行，禁止把手填身份当成可信飞书事件，或把令牌交给模型。

## Agent 调用契约

网关使用服务端配置的唯一业务数据库；SQL 执行、授权对象发现和 Agent 审批均不接收 `data_source_id`，旧请求带此字段会收到 `422 invalid_request`。`GATEWAY_SOURCE_ID` 仅用于标记 SQL 审计记录，不参与路由。

以运行中的 `/openapi.json` 为接口契约。`POST /api/sql-executions` 接受 HTTPS `Authorization: Bearer <后台签发的执行令牌>`，`Content-Type: application/json`。下面完全是虚构输入：

```json
{
  "sql": "SELECT id FROM pilot.orders WHERE id >= $1 ORDER BY id",
  "parameters": [10],
  "feishu_context": {
    "chat_type": "group",
    "chat_id": "oc_example_test_group",
    "sender_open_id": "ou_example_user",
    "app_id": "cli_example_agent",
    "message_id": "om_example_message"
  }
}
```

绑定参数与 SQL 分开提交，使用 PostgreSQL `$1 ... $n`。所有 `feishu_context` 字段必填，必须由 Agent 的可信运行时注入。模型不能决定上下文或接触执行令牌。应用必须与令牌登记范围一致；租户由管理库绑定，Agent 验证飞书事件是否来自该部署配置的租户。网关接口不接受 `tenant_key` 入参；旧客户端必须从 JSON 请求体中移除该字段（包括 `feishu_context.tenant_key`），否则返回 `422 invalid_request`。管理接口响应与后台页面也不暴露租户标识；服务端仍保留租户校验和审计归属。结果只回复来源会话。部门内测并不默认批准外部模型处理或会话留存。锁定查询、写语句、递归 CTE、集合操作、窗口函数及不在允许列表的函数等不支持。

成功返回 `{request_id, columns, rows, row_count, truncated}`，`row_count` 为实际返回行数；错误返回 `{error: {code, message, request_id}}`。不要在获得超时、未知执行结果或断线时自动重试同一次 SQL；`message_id` 只用于追溯，不是幂等键。令牌支持撤销，轮换可先签发新令牌再撤销旧令牌，明文只在签发响应提供一次。

### 查询当前飞书会话已授权的对象

生成 SQL 前，可信 Agent 可用同一执行令牌调用 `POST /api/sql-authorized-objects`。请求体只传和上例相同的 `feishu_context`，不传 SQL、参数或独立的主体 ID。Agent 从运行时配置和已核验的飞书事件组装请求，不把身份或令牌交给模型。

```json
{
  "request_id": "0123456789abcdef0123456789abcdef",
  "items": [{"schema": "pilot", "object_name": "orders", "kind": "table"}]
}
```

`items` 只包含已登记且当前飞书主体在该应用／租户下已有生效授权的业务表和视图（`kind` 为 `table` 或 `view`），按 schema 和对象名排序；没有授权时返回 `items: []`。群聊只看群授权，私聊只看发起人的个人授权。接口只查管理库，审计未提交时返回 `503 audit_unavailable`，不返回清单。清单是当次授权快照，不保证对象在业务库仍存在，也不替代 SQL 执行时的对象权限复核。部署接入可参考 [SQL 执行 Skill](skills/sql-gateway-execution/SKILL.md)。

### 查询表和列结构

Agent 可用同一个 `POST /api/sql-executions` 查询下列两个受限元数据视图，无需单独审批元数据视图。仍需有效执行令牌、匹配的应用/租户，以及受信任的飞书上下文。只返回**已登记且当前主体获授权**的对象：群聊只看群授权，私聊只看个人授权。没有可见对象时返回空结果；管理员的「对象目录」不是 Agent 的授权清单。

| SQL 引用 | 可查询字段 |
| --- | --- |
| `information_schema.tables` | `table_schema`、`table_name`、`table_type` |
| `information_schema.columns` | `table_schema`、`table_name`、`column_name`、`ordinal_position`、`data_type`、`is_nullable` |

```sql
SELECT table_schema, table_name
FROM information_schema.tables
WHERE table_type = 'BASE TABLE'
  AND table_schema NOT IN ('pg_catalog', 'information_schema')
ORDER BY table_schema, table_name;
```

要同时看到视图，可去掉 `table_type = 'BASE TABLE'`，或直接查询 `table_type`。查看列结构时可用 `SELECT column_name, ordinal_position, data_type, is_nullable FROM information_schema.columns WHERE table_schema = $1 AND table_name = $2 ORDER BY ordinal_position`，并把 Schema 和对象名作为请求参数传入。联表时使用别名限定列名，例如 `c.column_name`。其他系统目录、列默认表达式及额外元数据字段不开放。混合查询中的实际业务表或视图仍须逐个授权，元数据查询仍受审计、执行时间和结果限制。

## 管理后台和 Agent 发起飞书 OA

先执行管理库迁移（包含 `014_feishu_oa`）。默认关闭；启用前在网关服务端配置：

- `GATEWAY_FEISHU_OA_ENABLED=true`；`GATEWAY_FEISHU_APP_ID`、`GATEWAY_FEISHU_APP_SECRET`、`GATEWAY_FEISHU_TENANT_KEY` 与 Agent 已验证的飞书事件应用及租户一致。不要将密钥放在前端、Git 或模型上下文。读取自己应用的发起人 `open_id` 不需要开通网关的通讯录权限。
- `GATEWAY_FEISHU_APPROVAL_CODE` 指向启用的原生模板；给 `GATEWAY_FEISHU_APPROVAL_REASON_WIDGET_ID`（`textarea`）、`GATEWAY_FEISHU_APPROVAL_DETAILS_WIDGET_ID`（`fieldList`）、`GATEWAY_FEISHU_APPROVAL_OBJECT_WIDGET_ID`（明细的 `input`）配置实际控件 ID。当前模板必须能自动确定审批人。应用需要创建及查询审批实例的权限。
- `GATEWAY_FEISHU_OA_POLL_SECONDS` 默认 `30`（范围 `5`–`3600`）。每次最多处理 20 条到期记录，实例完成后停止轮询。变更应用前先处理完未结单据，否则旧范围停止同步；同一范围的存量申请保留原定义和表单快照。

管理后台中，`owner` / `operator` 从已登记的飞书个人主体选择申请人，主体 ID 使用飞书 `union_id`。服务端按所选 OA 应用在 `feishu_user_mapping` 中反查对应的 `open_id` 作为 OA 申请人，并以 `union_id` 关联主体。主体无该应用映射时拒绝申请，不接受独立的发起人字段，也不以群 ID 代替个人主体；群申请由可信 Agent 发起。未启用 OA 时返回 `503`，不创建本地审批。升级前执行管理库迁移 `015_admin_feishu_oa`；历史本地单不自动补发，仍按原规则处理。

Agent 使用执行令牌 `Authorization: Bearer …` 调用 `POST /api/agent/approvals`。请求在已核验的 `feishu_context` 之外传 `objects`（1–50 个已登记、去重的 `{"schema":"pilot","object_name":"orders"}`）或 `regex`（如 `{"schema":"pilot","pattern":"^sales_[0-9]{4}$"}`，二选一），以及 `reason`（显式申请理由，不附 SQL 或聊天内容）。群聊只申请群授权，私聊只申请发起人授权；不接受手动指定主体、模板、审批人或状态。发送时使用稳定的 `feishu_context.message_id`；同内容同令牌重试返回原申请，冲突返回 `409`。`202` 表示已落库，**不是提单成功或授权成功**。

管理员按「对象／正则」筛选后台及 Agent 申请，正则响应另外返回 `regex` 和 `rule_id`；Agent 只能用同一有效令牌 `GET /api/agent/approvals/{id}` 查看自己的申请。`status` 表示网关授权决定，`oa_status` 表示提交／同步进度：`queued`、`pending`、`approved`、`rejected`、`canceled`、`deleted`、`blocked`；`oa_instance_code` 在确认提单后返回。`oa_error` 非空时查看后台审批记录；故障或一致性校验失败会保留待审并重试，`blocked` 表示已通过但因本地登记不再满足而未授权。模板回写与冻结表单、发起人和实例关联不一致时不会新授权。管理员仍可依现有权限手动撤销已生效的授权，不可在网关手工批准 OA 单。

## 审计和故障处理

- 执行前 SQL 请求记录、加密 SQL 原文与放行审计同事务提交；失败直接返回 `audit_unavailable`，不会访问业务库。权限批准、令牌签发、撤销及相关审计也同事务提交。
- 业务查询完成后的审计写入失败会返回 `execution_outcome_pending`，不返回结果行。用请求 ID 查管理库 `sql_requests` / `audit_events` 与应用受控日志：超过配置时限但仍为 `executing` 的记录需要对账，不能认定未执行或自动重跑。
- `/readyz` 检查管理库迁移表，不探测业务库；业务库故障不会阻断已有记录查询。查询并发是每进程上限，预算要乘以实际工作进程数。结果限制约束 HTTP 响应，不能替代对单个业务字段大小的评审。
- 首期未实现行级过滤、MCP、自动幂等/对账任务或写操作。真实部门灰度前仍需确认首批权限清单、生产 LDAP 参数、留存和恢复流程。

### 生产上线门槛：业务 PostgreSQL 日志

应用脱敏错误响应不能阻止 PostgreSQL 自己记录 SQL。由有参数配置权限的 DBA 在业务 PostgreSQL 实例上设置角色与数据库的会话默认值，并核对目标版本是否支持所用参数。下例用 `gw_reader` 和 `gw_business` 代指实际执行角色和数据库；连接使用预先配置的 libpq service 和独立凭证文件，命令行不填写密码。无需给网关运行账号授予超级用户或参数 `SET` 权限。

```sh
psql -X -v ON_ERROR_STOP=1 'service=gateway-business-dba' <<'SQL'
BEGIN;
ALTER ROLE gw_reader IN DATABASE gw_business SET log_statement = 'none';
ALTER ROLE gw_reader IN DATABASE gw_business SET log_duration = 'off';
ALTER ROLE gw_reader IN DATABASE gw_business SET log_min_duration_statement = -1;
ALTER ROLE gw_reader IN DATABASE gw_business SET log_min_duration_sample = -1;
ALTER ROLE gw_reader IN DATABASE gw_business SET log_transaction_sample_rate = 0;
ALTER ROLE gw_reader IN DATABASE gw_business SET log_parameter_max_length = 0;
ALTER ROLE gw_reader IN DATABASE gw_business SET log_parameter_max_length_on_error = 0;
ALTER ROLE gw_reader IN DATABASE gw_business SET log_error_verbosity = 'terse';
ALTER ROLE gw_reader IN DATABASE gw_business SET log_min_error_statement = 'panic';
ALTER ROLE gw_reader IN DATABASE gw_business SET log_min_messages = 'panic';
COMMIT;
SQL
```

`log_min_messages = 'panic'` 也抑制普通错误的主消息（例如转换错误可能在主消息中含有输入值，`terse` 本身不会隐藏它）。普通查询故障改由网关的脱敏错误码、请求 ID 和审计记录排查。PostgreSQL 对 `PANIC` 没有更高的关闭阈值；限制紧急日志访问，不把可能含 SQL 的崩溃诊断或转储上传到常规日志链路。

上线前及日志配置变更后验收：

1. 回收网关和代理的旧物理连接，确保角色默认值在新连接生效。以**业务执行角色**通过网关所用的连接路径检查参数，不用 DBA 会话或 `SET ROLE` 代替。下例只查询配置元数据，不查询业务数据或打印原有 SQL：

   ```sh
   psql -X -v ON_ERROR_STOP=1 'service=gateway-business-exec' <<'SQL'
   SELECT name, setting, source FROM pg_settings
   WHERE name IN (
     'log_statement', 'log_duration', 'log_min_duration_statement',
     'log_min_duration_sample', 'log_transaction_sample_rate', 'log_parameter_max_length',
     'log_parameter_max_length_on_error', 'log_error_verbosity',
     'log_min_error_statement', 'log_min_messages'
   ) ORDER BY name;
   SQL
   ```

2. DBA 检查独立采集渠道，包括已启用的 `pgaudit`、`auto_explain`、查询统计导出、托管数据库查询诊断、连接代理和 APM。对这一角色关闭 SQL、参数和结果采集；不要将 `pg_stat_activity` 等视图里的查询文本导入监控，也不要开启入口的请求体或认证头日志。实例级或代理侧设置不能靠上面的角色配置代替。
3. 在使用同等日志配置的隔离环境，用已批准的合成表通过网关分别执行成功、数据库转换错误和超时场景。给合成 SQL 字面量和绑定参数使用两个不同的无敏感标记；检查本地及集中式日志、慢查询和追踪存储，只报告是否命中，不回显日志原文。两个标记和完整语句都不得出现，且仍能用请求 ID 查回脱敏审计和故障分类。任何输出渠道无法验证或关闭原文采集时，不接入真实数据。
