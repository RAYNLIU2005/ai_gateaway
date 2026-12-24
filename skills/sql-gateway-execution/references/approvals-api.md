# 飞书对象授权审批 HTTP 契约

审批针对群或个人的对象访问权，不是逐条 SQL 审批。部署时以目标网关的 `/openapi.json` 为准；在 Swagger 的 `agent approvals` 分组查看 Agent 接口。

| 操作 | 入口 | 认证与结果 |
| --- | --- | --- |
| Agent 提交对象授权申请 | `POST /api/agent/approvals` | 执行令牌、可信飞书上下文；`202` 返回本地申请 ID 和状态。 |
| Agent 查询申请 | `GET /api/agent/approvals/{entry_id}` | 同一有效执行令牌，`entry_id` 为上一步响应的 `id`；`200` 返回进度。 |
| 管理后台提交个人申请 | `POST /api/admin/approvals` | `owner` 或 `operator` 的管理会话及 CSRF；后台使用选中的已登记个人 `union_id`，服务端按 OA 应用从 `feishu_user_mapping` 反查 `open_id`，`201` 表示已入队。群申请走可信 Agent；Agent 不调用此接口。 |

## Agent 提交请求

可信运行时向配置好的网关发送 `Authorization: Bearer <运行时执行令牌>` 与 `Content-Type: application/json`，使用 HTTPS。工具只让模型提供 `objects`（1–50 个不同且已登记的 `schema` / `object_name`）和 `reason`（去掉首尾空白后 1–500 字）；运行时注入当前经核验的 `feishu_context`。用户须先确认对象和申请理由；对象发现接口只列已获授权的对象，不能用空清单来推断应申请什么。

下面是虚构 HTTP 请求体，用于说明字段；不要拿示例身份测试真实审批，也不要把整个 HTTP 请求体暴露给模型填写。

```json
{
  "feishu_context": {
    "chat_type": "group",
    "chat_id": "oc_example_group",
    "sender_open_id": "ou_00000000000000000000000000000001",
    "app_id": "cli_example_agent",
    "message_id": "om_example_message"
  },
  "objects": [{"schema": "demo", "object_name": "orders"}],
  "reason": "申请访问试点订单视图，用于核对周报数据。"
}
```

上下文五个字段必填。应用与网关配置的租户必须匹配执行令牌及 OA 范围；不传 `tenant_key`，Agent 仍须核验事件租户。`sender_open_id` 是当前应用下已核验的实际消息发送者。群聊 `group` 的授权主体是 `chat_id`，私聊 `p2p` 的授权主体最终使用飞书返回的 `union_id`，不是 `sender_open_id` 或私聊 `chat_id`；`open_id` 仅作为应用内映射和飞书 API 的调用参数。不要传独立的发起人、主体、模板、审批人、状态或 SQL。

提交结果不明确时，使用同一有效令牌、同一原始 `message_id`、相同上下文、对象和理由重试，网关返回原记录；同一应用、租户和消息绑定了不同令牌或不同内容时返回 `409 oa_message_conflict`。不要更换身份或伪造新消息 ID 来避开冲突。

## 查询进度与处理错误

提交接口与状态接口返回同一组字段。`id` 是网关申请 ID，不是飞书实例号。以下为新入队响应示例：

```json
{
  "id": "0123456789abcdef0123456789abcdef",
  "subject_type": "group",
  "subject_id": "oc_example_group",
  "status": "pending",
  "oa_status": "queued",
  "oa_instance_code": null,
  "oa_error": null
}
```

- `oa_status=queued` 表示等待发到飞书；`pending` 表示飞书待审批。`oa_instance_code` 非空才表明飞书已收单。由网关轮询飞书，Agent 只查网关状态。
- `oa_status=approved` 且 `status=approved` 表示已核验通过并写入授权；下一次查询仍须走授权发现和正常 SQL 执行接口复核。`rejected`、`canceled`、`deleted`、`blocked` 不授予权限；`blocked` 表示飞书已通过，但网关未能开通授权。
- `oa_error` 非空是网关的提单或同步错误码。保留原申请 ID 交给负责人排查，不因为卡在队列就重复新建申请。
- `401 invalid_execution_token` 或 `403 source_scope_mismatch`、`oa_scope_not_enabled`：停止，检查令牌、应用范围或 OA 配置，不换身份。提交时主体未登记返回 `404`；查询时不存在、不同令牌或管理后台的申请也返回 `404`。`422` 时修正输入或核对主体和对象登记，不凭猜测替换。
- `503 oa_disabled` 表示接口存在但 OA 未配置或未启用；要检查部署配置，而不是调用飞书或回退到本地审批。错误响应为 `{error: {code, message, request_id}}`，反馈错误码和请求 ID，不披露令牌或原始飞书上下文。
