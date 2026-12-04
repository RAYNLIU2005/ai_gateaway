# 配置唯一决定飞书租户：实施计划

> **历史实施计划**：保留当时的方案或步骤，不作为当前操作说明或待办。现行说明见[文档入口](../../gateway-design.md)。

设计：`docs/superpowers/specs/2026-11-27-configured-feishu-tenant-design.md`。

1. **网关契约与授权**：先在 `backend/tests` 添加缺配置、OpenAPI 无租户输入、兼容任意旧字段值、历史异租户令牌/授权/审批拒绝的用例。将 `Settings.feishu_tenant_key` 设为必填；在原兼容输入模型的预校验仅丢弃 `tenant_key`；保留严格其他字段校验。在 `execution.py` 通过 `require_agent_scope(token, app_id, tenant_key)` 校验服务端范围并把配置租户传给授权查找及审计；签发、候选应用、直接授权和目录取同一个 `settings.feishu_tenant_key`。OA 入队、读取、轮询及历史决定由配置租户约束。历史输出字段、撤销能力和数据库结构不变。同步 `.env.example`、接口与权限文档；通过 `make check-backend` / `make integration`，独立提交。
2. **管理后台**：先把请求测试期待改为不发送租户；从令牌签发、后台申请、直接授权、主体授权目录、SQL 联调的输入类型和表单移除字段，只按应用选择。保留历史响应和展示；同步操作文档。通过 `make check-frontend`，独立提交。
3. **可信联调客户端**：先补测试证明错误事件租户（含发送者错配）被忽略，正确事件发出的 `feishu_context` 不含 `tenant_key`；仅移除出站字段。保留 `FEISHU_TENANT_KEY` 事件校验并更新 `ai-agent/README.md`。通过 `cd ai-agent && uv run --locked python -m unittest -q`，独立提交。
4. **交付**：运行 `make check`、`make integration`、Agent 测试；核对工作区及本地提交。不自动改部署配置，不重启，不推送。
