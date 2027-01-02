# Gateway 工程地图

系统保留一个 FastAPI 应用和两个独立数据库连接池。外部契约按访问者区分，内部按业务职责分包。先根据变更内容定位维护点，再检查调用者及对应测试。

## 一次查询经过哪里

| 环节 | 飞书可信 Agent | 企业远程 MCP |
| --- | --- | --- |
| 协议、凭证与响应 | entrypoints/http/agent.py | enterprise/mcp.py |
| 身份 | modules/applications/agent_tokens.py、modules/identity/feishu_sync.py | enterprise/identity.py、modules/identity/enterprise.py |
| 准入 | modules/execution/agent.py | modules/execution/enterprise.py |
| 对象范围 | modules/authorization/objects.py、execution/personal_access.py | 企业准入事务内检查员工、授权实例、对象版本、工具策略 |
| 准入和完成审计 | modules/audit/agent.py | modules/execution/enterprise.py 的 admit_tool 与 finish_tool |
| 公共执行 | entrypoints/http/execution.py → modules/execution/run.py | 同一函数和容量限制 |
| 业务读库 | infrastructure/database/warehouse.py | 同一只读事务、超时及结果限制 |

一次发现可以只读管理库。两种准入返回不同的审核依据，只有准入成功且管理事务提交后才创建待执行回调。执行器获得容量后调用回调，HTTP 层监听断开并取消，数据库适配器读取并通过 modules/execution/serialization.py 转换结果。完成回调沿用渠道自己的审计方式。完成记录写入失败时保留待对账语义，不重跑 SQL。

不要为了复用工具而把企业身份填进飞书上下文。企业用户、飞书个人、群聊各自授权。不要拆散同一事务的授权判断、身份快照和审计写入。仓库中的执行库访问限制面向在线查询，目录同步、就绪检测和迁移仍按各自现有边界工作。

## 维护路径

- main.py 装配应用和资源生命周期。bootstrap/middleware.py 处理请求边界、拒绝审计及异常响应。HTTP 适配器完成协议转换，modules 不反向导入路由。新入口应接入共用执行生命周期，独立验证身份。
- execution/sql_policy.py 继续维护只读语法与对象解析。grants 负责授权写入和规则同步，approvals 保留 OA 工作流，admin 保留管理 API。查询侧有效授权读取与授权变更分别测试。
- contracts 按能力定义请求与响应模型，common 定义基础类型。schemas.py 是显式兼容导出。新增字段在所属契约修改，检查调用者和 OpenAPI；不要复制类型。execution/routes.py 只为历史导入保留，本仓库入口使用新路径。
- 模块内部按复杂度拆分。纯值对象与规则无需引入 Web 请求或连接池。共用执行流程由调用方传入延迟执行及完成回调。涉及现有存储的准入模块仍显式使用管理连接，避免在此次迁移中增加新的事务边界。
- 前端 src/main.ts 保留工作空间选择。workspaces/admin 负责传统管理壳和侧栏。features 下按 identity、applications、catalog、authorization、approvals、analytics、audit、execution、settings 聚合管理页面和专用逻辑。公共 Vue 组件保留在 components。shared/api/admin-http.ts 负责管理请求与错误转换，lib/api.ts 保留类型化管理接口。
- workspaces/enterprise 对应 /enterprise/ 与 /me，contracts.ts 定义类型，api.ts 分别请求管理员与员工数据，presentation.ts 负责展示计算，use-navigation.ts 处理历史和筛选。App.ts 保留界面编排，model.ts 只集中导出。visual/host.ts 与正式入口使用同一工作空间。移动组件时一起核对路由、动态导入、测试 mock 和可视化宿主。

## 公共工具与管理端协作

以下路径相对 `backend/gateway/`。通用 JSON 计算在 `shared/utils/json.py`。请求入口负责将解析错误映射到对应协议。执行层的 `json_cell` 保留数据库类型转换，`infrastructure/database/warehouse.py` 负责控制结果大小。

| 修改内容 | 管理端模块 | 维护边界 |
| --- | --- | --- |
| 请求依赖、ID、筛选和分页参数 | `admin/dependencies.py` | 保留 User 与 Editor 的认证差异及参数约束 |
| 角色与读取权限 | `admin/access.py` | require 做准入判断，写入时还需重新核验角色 |
| 管理会话和写事务 | `admin/sessions.py` | mutation 在事务内取锁并复核管理员状态 |
| 管理操作审计 | `admin/audit.py` | event 使用调用方会话，保留关联请求 ID，不自行提交 |
| 注册名称查询和分页 | `admin/queries.py` | list_page 在同一只读快照获取总数与当前页 |

旧入口 `admin/common.py`、`json_input.py` 和 `modules/execution/serialization.py` 的 json_size 导出供已有调用方迁移。仅在所属模块维护实现。在 backend 目录执行 `uv run --locked pytest -q tests/architecture/test_shared_utils.py tests/architecture/test_admin_exports.py` 检查边界与旧导入。

## 回归检查

1. 运行 make check。backend/tests/architecture 检查核心模块导入方向、共享执行入口、连接获取位置和旧导入。test_execution_lifecycle.py 覆盖容量已满、完结失败不重试。frontend/tests/workspaces.test.ts 覆盖个人隔离、统计去重与导航。
2. 运行 make integration，使用临时双 PostgreSQL 与 LDAP，不指向生产。对照已有审批、群聊、个人和 MCP 集成场景。
3. 纯迁移在两个版本 backend 目录分别运行下列命令，比较输出全文。再比对前端路由、正式构建、管理端和员工端关键操作。

```sh
uv run --locked python -c 'import json; from gateway.main import app; print(json.dumps(app.openapi(),sort_keys=True))'
```

本次无新环境变量、接口或数据库迁移。回退按相反顺序撤回相关提交，重新构建前后端。不要只移走新模块而留下引用新路径的入口。
