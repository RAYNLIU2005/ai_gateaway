# 企业 MCP 部署、接口与回滚

本次交付分支默认关闭工具入口。管理前台 `/enterprise/`，员工 `/me`，工具 `/mcp`。服务启用只门控工具；需要隔离身份、审批、发现或员工接口时还须执行下文入口封锁。接口清单见 [资源端点](endpoints.md)，策略定义见 [访问控制](../../backend/gateway/enterprise/access.py)。

## 隔离身份服务与 LDAP

1. 隔离网段内使用企业许可的 OAuth 服务或测试 Keycloak。以 [隔离模板](../../deploy/enterprise/compose.yaml) 在独立 Compose 项目启动，先在本机受限目录写入实例变量与引导密码文件，生成开发证书，配置 HTTPS 主机名，浏览器与 Gateway 只信任测试 CA。镜像版本及摘要需由实际运行环境录入。仅在管理网段访问管理 UI，首次引导后去掉引导凭证。模板依赖外部 LDAP 和证书，尚未跑通完整发行方链路。
2. 使用 gateway-lab realm。参考 [LDAP 联邦设置](../../deploy/enterprise/ldap.json) 在管理侧登记只读目录并单独注入 bind 凭据。由同网络的隔离 LDAP 提供 directory.test，禁止接生产目录。User Federation 选 LDAP，read-only、Import Users 开、Sync Registrations 关。配置 ldaps://、Users DN、只读 Bind DN、LDAP CA 与连接超时，Test connection 和 Test authentication。OpenLDAP 以 entryUUID 做不可变键，账号 uid、显示名 cn、部门 ou。映射不可变目录标识，强制唯一，禁止按显示名或邮箱合并。先用两名同名测试用户验证改名、禁用、删后同名重建。禁用信号必须进入实时内省，缓存目录同步无法满足时停止开放。
3. 工作台注册机密客户端，回调仅允许外部 ORIGIN 加 `/api/me/callback`。启用授权码、PKCE S256、RFC 9207 响应 iss 和资源指示。关闭隐式和密码授权。每个远程客户端分开注册，精确核验回调和系统浏览器，按已登记 client_id 放行。资源分别为 ORIGIN 加 /me 与 /mcp，范围分别为 workspace 和 gateway.read。Web cookie Secure、HttpOnly、SameSite=Lax。GET /api/me 返回 csrf_token，写请求同时要求同源 Origin 和 X-CSRF-Token。禁用第三方凭据透传。
4. 使用 [环境变量清单](../../.env.example) 的 GATEWAY_ENTERPRISE_ 段。ORIGIN 为无尾斜线的 HTTPS 公开源，ISSUER 精确到 realm。AUTH_URL、TOKEN_URL、INTROSPECTION_URL、REVOKE_URL 应为完整 HTTPS 地址。DIRECTORY 填目录唯一标识。WEB_CLIENT 与 CLIENT_SECRET 供机密客户端 Basic 认证。CLIENTS 以逗号分割，无空格。CA 指向容器内只读 PEM 文件。运行时通过受限 env_file 或密钥管理系统注入，IdP 重叠轮换机密、逐副本重启、验证新登录和内省后撤旧机密。SQL 原文保护密钥也保护站点 Cookie 与授权引用，轮换前先验证历史密文读取、设备补偿与会话失效的影响。
5. 身份服务按 token 表单内省，须返回 active=true、directory_active=true、iss、aud 单字符串、exp、iat、auth_time 整数秒、scope 及非空字符串 ("sub", "directory", "stable_id", "preferred_username", "name", "client_id", "sid")。sid 必须每个客户端的每次授权唯一并跨刷新稳定。撤销接口接受 sid 和 client_id，撤销整个授权与刷新能力后返回 revoked=true。以上为扩展契约，原生 Keycloak 默认字段与标准令牌撤销接口不能自动满足，需在可信授权平台核验与配置映射和实例吊销。不可区分授权实例时禁止开放。目录不可用、缺少断言、受众混用应拒绝。
6. 飞书 OA 复用现有企业应用与控件配置。TEMPLATE 指定企业个人模板，先由 owner 核验员工 UUID 对应当前租户 open_id，再按版本绑定。测试审批租户须核对发起人、控件 ID、对象世代、表单、实例及冻结模板。用错误模板、模拟拒绝、撤回、重复成功、下架、重启验证。工作进程按重试时刻领取，检查 review 和长期 pending。仅审批终态通过且本地写权事务成功后可读。飞书私聊和群聊令牌继续交由可信 Agent 核实。

## 代理、权限和调用

TLS 入口同源代理 /api/、/.well-known/oauth-protected-resource、/.well-known/oauth-protected-resource/mcp 与 /mcp。保留挑战、Authorization、Origin、Accept、协议版本和请求号，禁缓存、缓冲、请求体及回调查询串日志。以仓库 [Nginx](../../frontend/nginx.conf) 为内层。外层禁止第三方 Origin，设请求大小、独立路由并发和超时，业务超时小于代理超时。内省客户端超时 4 秒。没有容量基线时维持停服。MCP 采用 Streamable HTTP 无状态 JSON 应答，POST 支持 initialize、通知、tools/list、tools/call、ping。Accept 同时声明 application/json 与 text/event-stream。握手协商协议版本。401 挑战或 403 拒绝，工具失败看 isError 和服务端 tool_call_id。凭据仅在授权头，禁放 URL、参数、提示词及浏览器存储。

工具集为 list_authorized_objects,describe_table,read_rows,query_sql。详见 [输入模型](../../backend/gateway/enterprise/tools.py)。依次对应授权发现、结构、样本、受控查询。发现只记调用，执行才产生 SQL 记录。声明的 schema、table、columns、order_by 均要合法，值通过绑定参数传入。审批与目录可申请不赋予读取。查询归属由认证上下文派生。员工不能指定其他用户，目录和日志按本人过滤。个人 SQL 与会话走不同端点。原文仅 owner 能按需读取，审计后返回。审批状态与 SQL 状态独立。飞书历史缺乏可信来源时标为 unknown；旧 SQL 原文走原路径。

管理员查看沿用 current_admin，修改须登录、CSRF 与职责校验。owner 按 version 修改策略、用户状态、可见性、映射并直接授权；移除指定来源还允许 operator。目录可发现与读取分离，停止发现不会撤销已有来源。撤销按 employee + grant + generation 生效，版本过期 409 重新核查。列表使用 items/total/limit/offset/request_id，每页至多 100。混合查询按时间、编号、渠道排序；用户详情由本人的查询标识反查。审计与原渠道查询须分别验证 SQL、工具调用、活跃用户和缺失来源。

## 升级与回退

1. 复核 [主线记录](baseline.md)。执行角色禁止改业务库。备份管理库，隔离还原并检查对象与权限、旧请求状态、授权快照、OA 状态、原文保留和审计量。登记兼容镜像摘要、管理 schema、租户及版本。运行 `make install`、`make hooks`、`make check`、`make integration`。在隔离环境用 `uv run --locked python -m gateway.cli migrate`，使用原管理库迁移角色。新表包括 enterprise_users, enterprise_instances, mcp_policy, enterprise_visibility, enterprise_applications, enterprise_grants, mcp_calls, enterprise_queries, enterprise_originals。旧 SQL 表及私聊、群聊记录保留。040 的目录可见与服务开关初始关闭。核对 schema_migrations 按完整文件名只登记一次。
2. 部署兼容后端与静态包，验证旧入口后再接 IdP 和 OA。用限制范围的测试账号建立零授权身份，owner 在企业用户页核验目录对象及 OA 映射。测试两名员工、同名群、停复用、只读视图、只撤一个实例、查询与调用对账。经评审后按策略当前 version 开放批准工具，409 时重新读取版本。单独检查三客户端版本、真实回调、LDAPS、审批模板和压力数据。
3. 监控每分钟 401/403/503、策略和工具拒绝、并发、双池等待、超时、P95、无主记录与待补偿。发现权限串用、审计缺失或目录状态不可信立即关闭策略并封锁入口。保留管理入口核查。冻结新申请及同步工作进程，审计 OA 在途单、原文读取、吊销和补偿。终态不明的请求按 call_id 核查，禁止重发 SQL。管理库原文过期任务单独运行，检查授权、日志脱敏和原文密钥可用性。
4. 退回已验证兼容的镜像、静态包和代理配置。保留 040 的新表、ID、审计和新写入记录。对比旧 SQL 按状态总数、旧对象、授权、审计增量和服务可用性，确认恢复前逐单核对在途结果并清理遗留授权。隔离库重复升级对账有测试，镜像退回及真实恢复计时仍待演练。

以下查询以管理 schema 为 gateway 举例，使用只读运维连接检查。详情查看使用接口权限与审计。

```sql
SELECT version FROM gateway.schema_migrations ORDER BY version DESC LIMIT 5;
SELECT enabled,version,tools FROM gateway.mcp_policy;
SELECT status,count(*) FROM gateway.sql_requests GROUP BY status;
SELECT state,count(*),min(created_at) FROM gateway.enterprise_applications GROUP BY state;
SELECT count(*) FROM gateway.enterprise_instances
 WHERE revoked_at IS NOT NULL AND compensated_at IS NULL;
SELECT status,count(*) FROM gateway.mcp_calls GROUP BY status;
SELECT count(*) FROM gateway.enterprise_queries q LEFT JOIN gateway.mcp_calls c ON c.id=q.call_id
 WHERE c.id IS NULL;
SELECT count(*) FROM gateway.enterprise_originals WHERE expires_at <= now();
```

## 准入与流量

同一 ASGI worker 对同一员工并发工具数为 1，所有员工共享 max(1, execution_concurrency // 2) 个企业准入位置。发现也占位，超限调用写 mcp_busy 并返回工具错误。默认业务池并发 4 时最多 2 个企业工具同时准入。业务池仅 1 时无法预留飞书并发。管理连接、认证内省与飞书仍竞争运行资源，跨副本须在入口按已核验客户端和总量限速。实际承载须另测 T16。
