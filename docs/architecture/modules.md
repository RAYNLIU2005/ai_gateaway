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

## 数据模型维护地图

模型放置规则见根目录 [AGENTS.md](../../AGENTS.md)。以下路径相对 `backend/gateway/`。外部协议模型在 `contracts/`，模块内部传递的值在 `modules/<业务>/contracts.py`。仅在本地使用的辅助对象可以与代码共置。数据表映射统一放到 `modules/<业务>/infrastructure/orm.py`。

| 业务模块 | 管理库映射 | 维护时注意 |
| --- | --- | --- |
| identity | Administrator、AdminSession、FeishuSubject、GroupParticipant | DirectoryUser、Admin、Principal 分别表示目录用户、管理员会话值、企业员工身份。 |
| applications | ExecutionToken、GatewayApp、GatewayAppCategory | 令牌归签发和管理应用维护。执行使用令牌查验结果。 |
| catalog | ApprovedObject | 可选对象清单与用户实际拥有的访问权分开。 |
| approvals | Approval、RegexGrantRequest | 申请记录与已生效的授权规则分开。 |
| authorization | ObjectGrant、RegexGrantRule、RegexGrantSource | GrantSubject 由授权模块定义，执行与审计复用。 |
| execution | SqlRequest | Statement 表示待执行语句和绑定参数，Admission 表示准入结果。 |
| audit | AuditEvent | SQL 请求可被分析页读取，事件记录仍由审计模块维护。 |

`persistence/base.py` 只提供共用映射基础类。需要全量映射时导入 `gateway.models`，它显式加载上述模块。只导入基础类不能保证表已全部注册。清单仅涵盖已有 ORM 映射，使用 psycopg 的其他表仍以 SQL 迁移为准。现有跨表管理查询可组合多个映射，新增用例优先传递业务值，保留原有事务范围。

## 回归检查

1. 运行 make check。backend/tests/architecture 检查核心模块导入方向、共享执行入口、连接获取位置和旧导入。test_execution_lifecycle.py 覆盖容量已满、完结失败不重试。frontend/tests/workspaces.test.ts 覆盖个人隔离、统计去重与导航。
2. 运行 make integration，使用临时双 PostgreSQL 与 LDAP，不指向生产。对照已有审批、群聊、个人和 MCP 集成场景。
3. 纯迁移在两个版本 backend 目录分别运行下列命令，比较输出全文。再比对前端路由、正式构建、管理端和员工端关键操作。

```sh
uv run --locked python -c 'import json; from gateway.main import app; print(json.dumps(app.openapi(),sort_keys=True))'
```

4. 在同一环境下分别对基线与改动版本执行以下命令。纯结构迁移时逐项比对工具名、输入约束、表列属性与默认值。若有预期差异，在提交前说明影响范围并补充测试。

```sh
uv run --locked python - <<'PY'
import json
from gateway.contracts.mcp import MODELS
from gateway.models import Base

print(json.dumps({name: model.model_json_schema() for name, model in MODELS.items()}, sort_keys=True))
for table in Base.metadata.sorted_tables:
    print(table.name)
    for column in table.columns:
        print(column.name, repr(column.type), column.nullable, column.primary_key,
              repr(column.server_default), repr(column.server_onupdate))
PY
```

首次与拆分前的版本对比时，两边均可从 `gateway.enterprise.tools` 导入 MODELS。

本次无新环境变量、接口或数据库迁移。回退按相反顺序撤回相关提交，重新构建前后端。不要只移走新模块而留下引用新路径的入口。
