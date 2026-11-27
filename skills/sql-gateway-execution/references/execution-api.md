# SQL 执行 HTTP 契约与示例

以下字段名和示例对应当前网关。部署时以目标实例的 `/openapi.json` 为准。

对象访问申请由独立的[飞书 OA 审批接口](approvals-api.md)处理，不在 SQL 执行请求里传审批 ID。

## 请求如何组装

模型调用已接入的执行工具，只提供：

```json
{
  "sql": "SELECT id FROM demo.orders WHERE id >= $1 ORDER BY id LIMIT 20",
  "parameters": [10]
}
```

可信 Agent 运行时向预配置的 HTTPS 网关发送 `POST /api/sql-executions`，设置 `Content-Type: application/json` 和 `Authorization: Bearer <运行时执行令牌>`。下面的 HTTP 请求体全部是虚构示例；不要将示例身份用于联调，也不要把这整个请求体暴露成模型工具参数。

```json
{
  "data_source_id": "department_demo",
  "sql": "SELECT id FROM demo.orders WHERE id >= $1 ORDER BY id LIMIT 20",
  "parameters": [10],
  "feishu_context": {
    "chat_type": "group",
    "chat_id": "oc_example_group",
    "sender_open_id": "ou_example_user",
    "app_id": "cli_example_agent",
    "tenant_key": "example_tenant",
    "message_id": "om_example_message"
  }
}
```

`parameters` 可省略，默认空数组；按占位符编号依次提供 JSON 标量。`feishu_context` 的六个字段全部必填，`chat_type` 只接受 `group` 或 `p2p`；应用和租户必须与执行令牌登记范围匹配。`sender_open_id` 必须是实际发送者，不用群主、被 @ 的人或机器人替换。

## 发现可见对象

优先把授权发现注册为**不接收模型参数**的工具。可信运行时向同一网关发送 `POST /api/sql-authorized-objects`，复用上例的 HTTPS Bearer 认证、`data_source_id` 和完整 `feishu_context`，不传 `sql` 或 `parameters`。示例成功响应：

```json
{
  "request_id": "0123456789abcdef0123456789abcdef",
  "items": [{"schema": "demo", "object_name": "orders", "kind": "table"}]
}
```

`kind` 为 `table` 或 `view`；`items: []` 表示当前主体、应用和租户没有可见对象。响应只表示管理库当前登记授权，不探测业务库；不要缓存为跨会话清单，也不要当作后续执行授权。接口审计失败会返回 `503 audit_unavailable`，而不是空清单。

旧版部署没有发现工具时，可通过原执行工具列出当前会话获授权且已登记的表和视图：

```sql
SELECT table_schema, table_name, table_type
FROM information_schema.tables
ORDER BY table_schema, table_name
```

查看指定对象的结构，将 schema 和对象名分别作为参数传入：

```sql
SELECT column_name, ordinal_position, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = $1 AND table_name = $2
ORDER BY ordinal_position
```

两个受限元数据视图都走同一执行接口，仍校验令牌、飞书上下文和逻辑数据源，并受审计及结果限制。不要改查其他系统目录来绕过可见范围。

## 响应和验收

- 成功响应：`{request_id, columns, rows, row_count, truncated}`。`columns` 按顺序对应每行的值，`row_count` 是返回的行数。
- 网关错误响应：`{error: {code, message, request_id}}`。`audit_unavailable` 表示执行前审计不可用，没有访问业务库；`execution_outcome_pending` 表示执行结果待对账，不表示 SQL 未执行，也不会返回结果行。网络断线或代理失败可能拿不到网关响应，不能据此推断是否执行。
- 在有测试权限的环境，用来自已核验飞书事件的上下文验证：已授权查询成功，未授权对象或应用／租户不匹配时被拒绝；模拟超时或断线时客户端不自动重发。不要使用生产令牌、伪造身份或将响应行写入测试日志。
