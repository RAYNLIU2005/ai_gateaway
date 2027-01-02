# 企业 MCP 分支交付索引

当前为**待修订、未签收**。基线 `b89aec80e2254b700ca51629ab2cd6c8f07ee357`。随附证据只使用隔离服务、交接样例和主线空数据。管理、个人、工具与飞书的身份边界需同时保留。

| 交付 | 入口 |
|---|---|
| 源码 | [分支](https://github.com/RAYNLIU2005/ai_gateaway/tree/dev) · [MCP 和个人服务](../../backend/gateway/enterprise) · [管理与员工 UI](../../frontend/src/workspaces/enterprise) · [测试宿主](../../frontend/visual) |
| 存储 | [增量管理库迁移](../../backend/migrations/040_enterprise.sql) · [迁移前基线](baseline.md) |
| 部署 | [认证、目录、运维和退回](operations.md) · [环境变量](../../.env.example) · [隔离发行方模板](../../deploy/enterprise) |
| 接口 | [37 项接口](endpoints.md) · [四工具模型](../../backend/gateway/enterprise/tools.py) |
| 测试 | [检查与 T01–T16](acceptance.md) · [构建检查](evidence/check_delivery.txt) · [联测](evidence/integration.txt) · [正式构建 API 状态](evidence/live/api.json) |
| 实拍 | [主线 14 张](evidence/mainline) · [实际组件 64 张](evidence/actual) · [正式构建契约测试 12 张](evidence/build) · [正式构建业务接口 25 张](evidence/live) |
| 视觉异常 | [逐屏结果](visual.md) · [图文入口](evidence/visual-table.md) · [CSV](acceptance.csv) · [差异报告](evidence/diff/report.json) · [64 张差异图](evidence/diff) |

## 提交记录

代码和回归用例截至 `caf6851b65a45ce30cf2c3fac83fdba117fb37e0`。其后的报告与配置提交由分支历史标识。

```text
a63d61f docs(gateway): map enterprise screens and freeze integration boundaries
a2b4ff2 fix(audit): correlate direct grant events with their subject and object
81f4cab feat(storage): isolate enterprise identities, grants, calls and retained originals
30c05b9 feat(mcp): isolate resource authentication and share audited read-only execution
9299271 feat(workspace): enforce personal access, reviewed OA outcomes and scoped audit records
a8af623 feat(enterprise): validate approval bindings and project cross-channel records
32f1197 feat(console): add enterprise administration and employee workspace on separate sessions
8336560 test(console): exercise dialog, route and identity contracts on both build entries
8a98ef3 feat(mcp): limit concurrent tools per employee and reserve shared executor capacity
7c487d0 fix(console): align approval navigation and hide redundant single-page audit controls
caf6851 test(console): bind production workspace to the isolated FastAPI and directory stack
```

## 证据复核

在仓库根目录执行 `sha256sum -c docs/mcp/FILES.sha256` 检查证据。交接包按包内摘要单独复核。参考图存放在用户提供的只读包，实拍及中间回合归档均独立于该包。集成队列、授权实例、审批与 SQL 审核记录在隔离数据库内断言，测试退出后自动回收。
