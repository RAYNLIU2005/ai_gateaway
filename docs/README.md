# 系统文档

这里仅保留当前系统说明。历史设计稿和实施计划已清理，不再作为运行入口或待办列表。

| 主题 | 文档 |
| --- | --- |
| 代码职责与调用路径 | [工程地图](architecture/modules.md) |
| 快速开始和项目入口 | [根 README](../README.md) |
| 架构、数据流和安全边界 | [网关架构与安全边界](gateway-design.md) |
| HTTP 接口、认证和错误格式 | [接口契约](api.md) |
| 管理员、主体、对象授权和 OA | [权限与审批](permissions.md) |
| 部署、配置、迁移和故障处理 | [运维手册](operations.md) |
| 检查、发布和验收 | [验收清单](acceptance.md) |
| 跨应用个人权限绑定 | [跨应用个人权限](shared-personal-access.md) |
| 可信 Agent 接入 | [SQL 执行 Skill](../skills/sql-gateway-execution/SKILL.md) |
| Agent SQL 请求示例 | [执行接口参考](../skills/sql-gateway-execution/references/execution-api.md) |
| Agent OA 请求示例 | [审批接口参考](../skills/sql-gateway-execution/references/approvals-api.md) |
| 管理后台使用 | [管理后台使用说明](console.md) |
| 前端开发 | [前端 README](../frontend/README.md) |
| 仓库工程约束 | [AGENTS.md](../AGENTS.md) |

## 真源约定

- 运行中的 `/openapi.json` 是 HTTP 请求和响应的最终契约。
- `backend/migrations/` 是管理库结构的变更真源。
- [网关架构与安全边界](gateway-design.md)是系统边界和执行顺序的真源。
- [权限与审批](permissions.md)是角色、主体、对象授权和 OA 规则的真源。
- [运维手册](operations.md)是本地运行、部署、迁移和故障处理的真源。
- [验收清单](acceptance.md)是当前测试门槛的真源。

文档中的示例身份、令牌、数据库名和业务对象均为虚构值。不要把示例直接用于真实调用，也不要把真实凭证或业务数据写回仓库。
