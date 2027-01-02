# 运维手册

本文覆盖本地开发、配置、Compose 部署、管理库迁移、生产发布和故障处理。系统架构见[网关架构与安全边界](gateway-design.md)。

## 依赖和检查

需要 Python 3.11 到 3.14、`uv`、Node.js 20.19.x 或 22.12 及以上版本、npm、Git、PostgreSQL 客户端工具和 OpenLDAP 测试工具。

```sh
make install
make hooks
make check
```

`make check` 执行后端格式、静态检查、类型检查和单元测试，以及前端格式、静态检查、类型检查、测试和生产构建。集成链路使用临时 PostgreSQL 双库和 OpenLDAP。

```sh
make integration
```

集成测试需要本机可用的 PostgreSQL 和 OpenLDAP。工具不在 `PATH` 时设置 `PG_BIN`、`SLAPD` 或 `LDAP_SCHEMA_DIR`。测试服务只使用临时目录和回环端口，结束时清理。

## 本地开发

先复制配置样例并填写未跟踪的 `.env`。不要提交 `.env`，不要在终端输出完整配置。

```sh
test -e .env || install -m 600 .env.example .env
make serve-backend
make serve-frontend
```

开发环境使用

```dotenv
GATEWAY_ADMIN_ORIGIN=http://127.0.0.1:5173
GATEWAY_SECURE_COOKIE=false
GATEWAY_LDAP_URI=ldap://127.0.0.1:389
GATEWAY_LDAP_ALLOW_PLAINTEXT=true
```

明文 LDAP 只允许回环开发。正式环境使用 HTTPS 管理源和 Secure Cookie，默认通过 LDAPS 或 StartTLS 连接目录。

## 配置分组

`.env.example` 是配置键的完整样例。生产配置至少需要以下几组值。

| 分组 | 关键配置 | 说明 |
| --- | --- | --- |
| 管理库 | `GATEWAY_MANAGEMENT_DB_HOST`、`PORT`、`NAME`、`USER`、`PASSWORD`、`SSLMODE`、`SSLROOTCERT`、`SCHEMA` | 管理库账号拥有网关管理对象，只连接管理库 |
| 业务库 | `GATEWAY_EXECUTION_DB_HOST`、`PORT`、`NAME`、`USER`、`PASSWORD`、`SSLMODE`、`SSLROOTCERT` | 业务账号只读，只授予审核过的业务对象 |
| 管理来源 | `GATEWAY_ADMIN_ORIGIN`、`GATEWAY_SECURE_COOKIE` | 正式环境使用 HTTPS 和 Secure Cookie |
| OpenLDAP | `GATEWAY_LDAP_URI`、`BASE_DN`、`BIND_DN`、`BIND_PASSWORD`、`LOGIN_ATTRIBUTE`、`CA_FILE` | 只读查询账号查找管理员，用户密码由 LDAP 校验 |
| 加密 | `GATEWAY_SQL_ORIGINAL_KEY` | SQL 原文密文的 Fernet 密钥，必须独立保管和备份 |
| 飞书范围 | `GATEWAY_FEISHU_TENANT_KEY`、`GATEWAY_SOURCE_ID` | 租户固定在网关配置中，来源标签只用于审计 |
| 资源上限 | `GATEWAY_MAX_BODY_BYTES`、`MAX_ROWS`、`MAX_RESULT_BYTES`、`EXECUTION_TIMEOUT_MS`、`EXECUTION_CONCURRENCY` | 请求体、结果和执行并发上限 |
| 目录同步 | `GATEWAY_CATALOG_SYNC_INTERVAL_SECONDS` | 业务对象元数据扫描间隔，范围为 1 到 86400 秒 |
| 飞书 OA | `GATEWAY_FEISHU_OA_ENABLED` 及 OA 模板字段 | 只在服务端启用并配置完整时提单和轮询 |
| 正则授权 | `GATEWAY_REGEX_GRANT_SCHEMAS`、`GATEWAY_REGEX_GRANT_OA_ENABLED` | 精确 schema 白名单和 OA 开关 |
| 应用注册 | `GATEWAY_APP_REGISTRY_REQUIRED` | 是否要求调用应用先登记 |

管理库和业务库必须使用不同数据库名、不同账号和不同连接池。`GATEWAY_SQL_ORIGINAL_KEY` 与飞书应用密钥加密 key 分开保管。需要登记网关应用 App Secret 时，再设置 `GATEWAY_FEISHU_APP_SECRET_KEY`，服务端只保存密文。

## 管理库初始化

应用进程不会自动迁移数据库。第一次部署或升级时显式运行

```sh
cd backend
uv run --locked python -m gateway.cli migrate
uv run --locked python -m gateway.cli bootstrap-owner <LDAP用户名>
uv run --locked python -m gateway.cli register-object <schema> <object_name> table
uv run --locked python -m gateway.cli register-object <schema> <object_name> view
```

`bootstrap-owner` 只能在管理员表为空时使用。对象登记只允许登记经数据负责人复核的表或视图，不会修改业务库，也不会直接授予任何飞书主体权限。

升级前先备份管理库。迁移只连接管理库，并要求配置中的 `GATEWAY_FEISHU_TENANT_KEY` 与现有管理库绑定一致。不能通过修改环境变量把已有管理库切换到另一个飞书租户。发生不兼容迁移时，先停止旧后端，再备份、迁移和验证。

## Docker Compose

Compose 使用外部 PostgreSQL 和 OpenLDAP，不创建数据库、目录或测试 Agent。迁移服务成功退出后才启动后端，后端通过 `/readyz` 后才启动前端。后端不发布宿主机端口，前端通过同源入口代理 `/api`。

首次配置

```sh
test -e .env || install -m 600 .env.example .env
docker compose --env-file /dev/null config --quiet
docker compose --env-file /dev/null up --build -d --wait
curl --fail http://127.0.0.1:8080/readyz
```

Compose 读取 `env_file` 的字面值。不要给值包额外引号，也不要用 `source` 代替 Compose 读取。PostgreSQL 和 LDAP CA 放在 `deploy/certs/`，按只读方式挂载到容器。数据库 `SSLMODE` 默认使用 `verify-full`，证书必须匹配主机名或 IP。

生产镜像使用

```sh
docker compose -f compose.yaml -f compose.production.yaml up -d --wait
```

生产发布由 `vX.Y.Z` 标签触发。CI 构建并校验带有版本号和提交 SHA 标签的后端、前端镜像。部署脚本快进服务器工作树，更新镜像变量，拉取并校验镜像标签，重启 Compose，最后检查正式 HTTPS `/readyz` 返回 `200`。

## CI/CD

构建任务需要受保护的 `DOCKER_REGISTRY_SERVER`、`DOCKER_REGISTRY_USER` 和 `DOCKER_REGISTRY_PASSWORD`，并且 Runner 具备 Buildx 所需的 Docker 权限。部署任务需要受保护的 `SSH_PRIVATE_KEY` 和 `SSH_KNOWN_HOSTS`，以及 `APP_DEPLOY_HOST` 和 `APP_DEPLOY_USER`。生产环境的部署权限由 GitLab 环境保护规则控制。

发布流程只接受 `vX.Y.Z` 标签。后端和前端镜像分别推送到

```text
${DOCKER_REGISTRY_SERVER}/default/ai-chat-gateway/backend:vX.Y.Z
${DOCKER_REGISTRY_SERVER}/default/ai-chat-gateway/frontend:vX.Y.Z
```

构建任务给镜像写入版本和提交 SHA 标签，并拉回镜像进行校验。部署任务确认标签指向默认分支中的本次提交，快进更新服务器工作树，写入 `GATEWAY_IMAGE_VERSION`、`GATEWAY_RELEASE_COMMIT`、`GATEWAY_BACKEND_IMAGE` 和 `GATEWAY_FRONTEND_IMAGE`，再重启 Compose。迁移服务和后端使用同一版本的后端镜像。

## LDAP 和会话

生产默认使用 LDAPS 或 StartTLS。只有在明确接受链路风险时才启用 `GATEWAY_LDAP_ALLOW_PLAINTEXT_PRODUCTION=true`，同时必须使用 `ldap://` 和 Secure Cookie。服务启动会记录明文 LDAP 告警。

会话有效期由 `GATEWAY_SESSION_TTL_SECONDS` 控制。停用管理员或改变角色后，下一次后台请求重新检查管理库角色并失效。定期清理过期会话和登录限流记录

```sh
cd backend
uv run --locked python -m gateway.cli cleanup-sessions
```

## SQL 原文留存和密钥

SQL 原文只在管理库以 Fernet 密文保留 90 天。原文读取只允许所有者，读取行为写入审计。清理任务在后端启动时和每 5 分钟运行一次。清理失败时保留概要并告警，不要替换仍在使用的密钥。密钥轮换需要先设计旧记录的解密和重加密流程。

不要把令牌、密码、应用密钥、聊天正文、绑定参数、SQL 原文、查询结果或展开后的 Compose 配置写入仓库、测试样例、前端构建产物或日志。

## 业务 PostgreSQL 日志

业务执行账号的会话默认值应关闭 SQL 文本、参数和普通错误中的敏感内容采集。由 DBA 在业务数据库上为执行角色配置并核对目标 PostgreSQL 版本支持的参数，至少检查以下项目

| 参数 | 目标 |
| --- | --- |
| `log_statement` | `none` |
| `log_duration` | `off` |
| `log_min_duration_statement` | `-1` |
| `log_min_duration_sample` | `-1` |
| `log_transaction_sample_rate` | `0` |
| `log_parameter_max_length` | `0` |
| `log_parameter_max_length_on_error` | `0` |
| `log_error_verbosity` | `terse` |
| `log_min_error_statement` | `panic` |
| `log_min_messages` | `panic` |

回收旧连接后，以网关实际使用的业务执行角色检查新连接的 `pg_settings`。同时核对 `pgaudit`、`auto_explain`、查询统计导出、连接代理、APM 和托管数据库诊断，避免这些渠道继续采集 SQL、参数或结果。使用合成数据执行成功、转换错误和超时场景，确认日志中没有完整 SQL、参数标记或结果行，并仍能通过请求 ID 查询脱敏审计。

## 监控和故障处理

使用网关 `request_id` 关联响应头、错误体、应用日志和管理库记录。

SQL 执行返回 503 时，响应和 `sql_requests.error_code` 只保留稳定错误码。`gateway.execution` 日志会按同一 `request_id` 记录异常类型、底层详情和堆栈，不记录 SQL、参数或查询结果。

| 现象 | 处理 |
| --- | --- |
| `audit_unavailable` | 视为未访问业务库。检查管理库连接、迁移状态和审计写入权限 |
| `execution_unavailable` | 检查业务库连接和连接池。使用 `request_id` 查看 `gateway.execution` 日志中的底层详情 |
| `execution_outcome_pending` | 不能判断 SQL 未执行。使用请求 ID 核对 SQL 记录和受控日志，完成对账前不要自动重跑 |
| `execution_timed_out` | 检查业务库负载、语句超时和执行账号权限。不要放宽全局超时替代对象评审 |
| 目录同步失败 | 保留上次成功快照，不根据失败快照补授或撤销。修复业务库元数据连接后等待下一轮同步 |
| OA 卡在队列 | 查看 `oa_status` 和 `oa_error`，确认服务端飞书凭据、模板控件和轮询 worker。不要改用后台手工批准 |
| `/readyz` 失败 | 先检查管理库连接、迁移表和管理库 schema。该探针不验证业务查询权限 |

上线前需要在真实双库和 OpenLDAP 上验证备份恢复、执行账号不能连接管理库、管理账号不能连接业务库、业务账号不能写业务对象、拒绝路径不触达业务库和数据库日志不采集敏感 SQL 或参数。

控制台版本切换请先阅读[控制台升级与历史核对](console-upgrade.md)，在停写窗口对管理库做可恢复备份与前后核对，再决定是否补齐群内触发人。

## 迁移 040 与停服回退

管理入口 `/enterprise/` 使用原管理员会话。员工入口 `/me` 使用独立企业会话。远程 `/mcp` 仅接受指定资源的员工 Bearer，按员工、来源和对象版本核验。飞书可信上下文与群聊、个人和跨应用授权继续沿用原规则。复核 [接口索引](mcp/endpoints.md)、[部署与回滚](mcp/operations.md)、[验收记录](mcp/acceptance.md) 和 [逐屏报告](mcp/visual.md)。
