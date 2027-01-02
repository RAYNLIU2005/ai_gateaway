# 资源端点索引

路由由企业模块的 FastAPI 声明提取。请求模型、约束和返回码以同一构建的 /openapi.json 为准。管理与个人会话规则见 [运维与契约](operations.md)。

| 请求 | 实现 |
|---|---|
| `PATCH /api/admin/mcp-service` | [access.py](../../backend/gateway/enterprise/access.py) |
| `PUT /api/admin/enterprise-visibility` | [access.py](../../backend/gateway/enterprise/access.py) |
| `PUT /api/admin/enterprise-users/{user_id}/oa-binding` | [access.py](../../backend/gateway/enterprise/access.py) |
| `PATCH /api/admin/enterprise-users/{user_id}` | [access.py](../../backend/gateway/enterprise/access.py) |
| `POST /api/admin/enterprise-users/{user_id}/grants` | [access.py](../../backend/gateway/enterprise/access.py) |
| `DELETE /api/admin/enterprise-users/{user_id}/grants/{grant_id}/sources/{source_id}` | [access.py](../../backend/gateway/enterprise/access.py) |
| `POST /api/me/applications` | [access.py](../../backend/gateway/enterprise/access.py) |
| `DELETE /api/me/authorizations/{instance}` | [access.py](../../backend/gateway/enterprise/access.py) |
| `POST /api/me/logout` | [access.py](../../backend/gateway/enterprise/access.py) |
| `GET /api/me/login` | [identity.py](../../backend/gateway/enterprise/identity.py) |
| `GET /api/me/callback` | [identity.py](../../backend/gateway/enterprise/identity.py) |
| `GET /.well-known/oauth-protected-resource/mcp` | [mcp.py](../../backend/gateway/enterprise/mcp.py) |
| `GET /.well-known/oauth-protected-resource` | [mcp.py](../../backend/gateway/enterprise/mcp.py) |
| `POST /mcp` | [mcp.py](../../backend/gateway/enterprise/mcp.py) |
| `GET /api/admin/mcp-service` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/me` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/me/summary` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/me/connection` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/me/workspace` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/admin/enterprise/overview` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/me/catalog` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/me/grants` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/me/authorizations` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/admin/enterprise-users` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/admin/enterprise-users/{user_id}` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/admin/enterprise-users/{user_id}/grants` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/me/applications` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/me/applications/{entry}` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/admin/enterprise-approvals` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/admin/enterprise-approvals/{entry}` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/admin/mcp-calls` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/admin/mcp-calls/{entry}` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/me/sql-requests` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/me/sql-requests/{entry}` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/admin/enterprise-queries/{entry}/original` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/admin/enterprise/requests` | [records.py](../../backend/gateway/enterprise/records.py) |
| `GET /api/admin/enterprise/navigation` | [records.py](../../backend/gateway/enterprise/records.py) |
