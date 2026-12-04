# 飞书 SQL 联调 Agent（仅测试）

`ai-agent/` 是本仓库的独立联调工具，目前仅供测试。不随网关部署或启动，不接入生产流量；是否转为正式服务另行评估。

在飞书里私聊机器人，发送 `/sql smoke`，验证真实飞书身份能否通过 `ai-chat-gateway` 执行一条固定查询。Agent 独立运行，无公网回调、不接模型、不修改网关。不接受聊天中提供的 SQL 或身份字段。生产接入边界见[网关 Agent 调用契约](../README.md#agent-调用契约)。

## 1. 准备网关与飞书

1. 准备可访问的测试网关；在管理后台签发独立短期执行令牌，应用和租户范围须与下方配置一致。执行使用网关配置的唯一业务库，不在 Agent 请求中选择数据源。不要使用管理会话凭证。
2. 在飞书开放平台的企业自建应用启用机器人，配置机器人接收单聊消息及以应用身份发送消息所需权限，并限制应用可用范围。事件订阅使用「长连接」模式，添加 `im.message.receive_v1`（接收消息），发布包含这些变更的版本。若后台要求先检测到长连接，再保存订阅，则先完成下方配置并启动 Agent，再回到控制台保存。
3. 从可信飞书来源取得 `tenant_key` 和测试人员在**同一飞书应用下**的 `open_id`。不要填工号、邮箱、`user_id` 或 `union_id`。在客户端配置 `FEISHU_TENANT_KEY`，使其与网关 `GATEWAY_FEISHU_TENANT_KEY` 一致。客户端仍用它核验飞书事件和发送者租户，但不把 `tenant_key` 放进网关请求。如果测试业务对象，在网关登记个人主体并为同一 `app_id` 授予测试表；群授权不会影响这项私聊测试。

## 2. 本机运行

需要 Python 3.11+ 和 `uv`。在本仓库的 `ai-agent/` 目录执行：

```sh
uv sync --locked
(umask 077; cp -n .env.example .env)
```

在本机编辑 `.env`，填 `FEISHU_APP_ID`、轮换后的 `FEISHU_APP_SECRET`、`FEISHU_TENANT_KEY`、`FEISHU_ALLOWED_OPEN_IDS`（逗号分隔）、`GATEWAY_BASE_URL`和 `GATEWAY_EXECUTION_TOKEN`。不要在聊天、命令行参数、测试样例或 Git 中放真实凭证。`GATEWAY_BASE_URL` 只填 origin，例如 `https://gateway.example.test`；只有 `127.0.0.1` 或 `::1` 可用 HTTP。不走 HTTP 代理，也不会跟随网关重定向。

```sh
uv run --locked --env-file .env python agent.py
```

进程输出“正在连接”不代表联调已通过；请用目标账号私聊机器人发命令，并核对回复及网关运行记录。

## 3. 验收

| 操作 | 预期 |
| --- | --- |
| 允许的账号私聊 `/sql smoke`，不配置 `GATEWAY_SMOKE_SQL` | 默认查询 `information_schema.tables`，返回状态、行数及 `request_id`。`0 行` 也是成功，仅说明当前个人没有可见对象。 |
| 设置 `GATEWAY_SMOKE_SQL` 为一条固定的业务测试表只读查询，重启后用已受权个人发送命令 | 成功并返回行数；通过 `request_id` 在管理后台核对来源主体、对象权限及执行状态。 |
| 同一条固定查询，撤销该测试表对个人的授权后发送一条新的命令 | 网关拒绝；预期 HTTP 403、`object_not_granted`，并可在后台核对拒绝记录。 |
| 群聊、未允许的用户，或消息附加其他 SQL | Agent 不请求网关，也不回复。 |
| 断线、超时或回复失败 | 不自动重试 SQL；先检查网关运行记录，不要因没收到回复就直接重发。 |

只向原消息回复执行状态、已知错误代码、返回行数和 `request_id`，不回复数据行或原始错误文本。进程内按消息 ID 去重一小时，仅建议单实例运行；重启会丢失去重状态，它不是跨进程幂等方案。队列满时不接收更多命令。联调完停止 Agent 并撤销测试令牌。

## 离线验证

```sh
uv run --locked python -m unittest -v
```

测试使用飞书 SDK 的事件类型与本机模拟 HTTP 服务。它不能证明飞书订阅、网关授权或业务库已联通；真实链路需完成上述飞书和网关配置后验收。
