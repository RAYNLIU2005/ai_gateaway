# 测试报告与实施验收清单

状态为 **未通过整体签收**。代码基线 `b89aec80e2254b700ca51629ab2cd6c8f07ee357`，本轮应用及测试代码 `7c487d0d9aa9b422400864e6ffce16f721bf5cf5`。分支为 dev。下方证据来自隔离环境。远端提交记录用 `git log --reverse --oneline b89aec80e2254b700ca51629ab2cd6c8f07ee357..dev` 核对。

## 实测与范围

| 命令 | 结果 | 回执 |
|---|---|---|
| make check | 退出 0。类型、格式、构建、单测通过。后端 182，前端 114，见日志中的既有告警 | [最后全量](evidence/check_delivery.txt) |
| make integration | 退出 0。46 项通过，182 项未选，管理与业务 PostgreSQL 双库及 OpenLDAP | [执行](evidence/int_delivery.txt) · [逐项复跑](evidence/integration.txt) |
| docker compose -f deploy/enterprise/compose.yaml config -q | 仅本地占位配置解析，退出 0 | [模板](../../deploy/enterprise/compose.yaml) |
| release.py | 8 组通过，12 张正式构建 PNG。浏览器请求被本地夹具接管。登录与 OA 无外发 | [检查](evidence/build/checks.json) · [截图目录](evidence/build) |
| capture.py / compare.py | [逐屏视觉报告](visual.md)。尚未签收 | [逐图矩阵](acceptance.csv) |

企业测试 [集成源码](../../backend/tests/test_integration.py) 中的 test_enterprise_database_boundary、test_enterprise_pkce_callback、test_enterprise_upgrade_preserves_legacy_rows 使用真实管理库、只读业务库与认证替身。客户端授权测试以返回声明模拟内省，回调测试校验换码所带 verifier。外部 OA 使用合成数据调用写权函数。LDAP 真实连接验证属于既有管理认证。原文、结果、凭证和真实人员数据禁止用作复现输入。[单元与边界用例](../../backend/tests/test_enterprise.py) 覆盖 test_claim_isolation, test_tools_reject_context, test_bound_filters_and_metadata, test_discovery_challenge_boundary, test_json_rpc_handshake。

此前失败已复核。一次替换夹具模板误改到原审批断言，已按 main 恢复动态模板 ID。集成库时间与秒级登录令牌存在边界，测试签发器现在从停用后的库时间向前推进，仍先断言旧令牌拒绝。新测试与既有管理员登录共享限流桶，已按其余隔离用例分配独立回环地址。原飞书 OA 在恢复租户后通过已有 due() 固定测试时刻。最终全量记录及逐名复跑均保留。未调整产品限流、审批策略与 SQL 只读门槛。

## T01–T16

每项的结果覆盖整行标准。通过的子断言留在证据栏。员工看不到的测试对象和 LDAP 账号均由隔离脚本创建。接口入口和角色见 [契约与运行手册](operations.md)。

| 编号 | 输入 | 通过的子断言及回执 | 仍缺证据或未达标 | 整项 |
|---|---|---|---|---|
| T01 | 同名员工与群 | test_enterprise_database_boundary 验证新员工目录为零、本人授权后可见一项，第二人仍为零。test_department_pilot 覆盖原飞书主体。 | 同名 LDAP、私聊、群聊三方同屏对照缺失 | 未验证 |
| T02 | 跨员工资源 | A 的请求号由 B 读取 404，B 删除 A 实例 404，缺 CSRF 为 403。员工访问管理导航 401。 | 跨人申请编号、导出与缓存全组合未验证 | 未验证 |
| T03 | 三个客户端 | test_enterprise_pkce_callback 验证回调 S256、state、iss、重复参数、流程 cookie 清除。TestClient 使用隔离授权内省函数。 | 三个客户端的真实版本、LDAP 登录、Grant 拆分及刷新吊销均待测 | 未验证 |
| T04 | 认证拒绝 | 声明单测验证失效、错误颁发者、客户端、目录状态与受众。集成验证错端令牌 401、跨源 403、非法协议 400、工具与策略停用。 | 企业目录停用传播与逐种拒绝的业务库零连接计数缺失 | 未验证 |
| T05 | 停用恢复 | 旧令牌停用 403，恢复后仍被拒。以数据库时间栅栏驱动测试签发时间，重新登录可访问。 | 改名、同名复用与目录端真实变更待验 | 未验证 |
| T06 | OA 冻结与生效 | 同一提交键并发两次同一申请，改原因及同对象其他键冲突。错误申请人或表单无授权，双线程激活后有效来源一条。D06 验证空原因为错。 | 真实 OA 远程创建、延迟终态、写入异常、重启及下架全链待测 | 未验证 |
| T07 | 移除单一来源 | 直接授予后可读，删除后禁止。过期版本重复删除返回 409，生效新 OA 后历史保留。 | 同对象多源同时有效及双窗口并发撤销缺端到端记录 | 未验证 |
| T08 | 只读与对象核验 | 四工具经真实受限 PostgreSQL 断言。参数化读取成功，未授权 JOIN、跨员工 SQL、多语句、系统目录和身份注入被拒。 | MCP 嵌套 CTE、大结果截断和全部元数据旁路负例待验证 | 未验证 |
| T09 | 调用与执行分离 | 发现、读样本、查询与拒绝入库，按 query_id 查询。A18 验证发现无 SQL。 | 完整取消、长查询超时、断连释放与终态故障恢复待验证 | 未验证 |
| T10 | 审计和原文 | owner 读回测试语句，A23/D10 断言原文控件缺失，员工跨主体查询 404。 | 拒绝快照、过期清理、各角色 API、原文读取事件反查尚缺组合演练 | 未验证 |
| T11 | 故障补偿 | 吊销时管理库立即阻断，重复删除 204。隔离 IdP 成功回执后确认补偿时间写回。 | 管理库准入与终态故障注入、补偿耗尽告警、完整脱敏扫描待测 | 未验证 |
| T12 | 多渠道统计 | A01 固定 8,836 / 94.85%，A04/A05 切换。集成断言统一列表可访问。 | 尚缺独立 SQL 全维度核算、海量分页和过滤回退全覆盖 | 未验证 |
| T13 | 主线能力 | test_department_pilot、test_direct_object_grants、OA、规则、应用生命周期等主线集成通过，14 张主线空接口截图保留。 | R01–07 的完整操作、联动筛选和所有角色逐按钮回归待核 | 未验证 |
| T14 | 移动端与键盘 | 64 张原定视口采集。正式构建 [390, 850, 1100, 1440] 下按 2 身份分别断言菜单、返回、Esc、作用域与 409。 | 逐图失败见视觉清单。尚缺所有缩放、长文本和系统深色交互认证。 | 失败 |
| T15 | 迁移与回退 | test_enterprise_upgrade_preserves_legacy_rows 在独立 schema 逐个执行到 039，写入旧请求、审计与目录，重复迁移两次核对快照、服务默认关闭、企业授权零条。 | 旧镜像实际回退重启与完整备份恢复、非空历史授权对账仍需演练 | 未验证 |
| T16 | 负载隔离 | 占用同用户准入后，真实 HTTP 工具调用返回 mcp_busy，原准入占用和业务执行槽可用性断言通过。 | 缺容量基线、混合持续压力、连接池饱和、长 SQL 与飞书 P95 | 未验证 |
## 功能复核与发布条件

- 管理入口保留主线的真实权限、分类、联调、历史查询和设置操作。部分列表详情、编辑、规则预览和 SQL 验证跳至旧路由，未达到原位交互要求。主线 14 张截图只反映改动前页面。参见 [主线基线](baseline.md) 和 [实拍](evidence/mainline)。
- 个人访问按员工 UUID 取数，企业身份与飞书授权分表。工作台采用聚合读模型，部分摘要从分页结果计算，超过 30,000 条会提示未加载完毕。导航中部分管理摘要只取前 500 条。服务端全量统计、长列表下的精确总计与多源展示待复核。控制台依赖同源代理和已配置身份提供者，生产交互与认证仍需实机回归。
- 企业员工自助审批禁止由后台手动决定。补偿、目录停用、紧急停服要在真实发行方验证。OA 的提交和远端状态同步缺少完整合同测试。尚未建立三个目标客户端的版本与回调实测清单、隔离目录的实时内省映射及生产容量参数。当前分支保留功能默认关闭状态。
- [迁移和恢复步骤](operations.md) 供隔离复核。未执行生产发布、正式身份绑定、外部审批、实际业务库查询或镜像回退。签收需逐屏视觉、逐项交互、真实集成及恢复证据。

## 正式构建与真实业务接口

额外执行 [live.py](../../tests/visual/live.py)，进程退出 0。Chromium 加载 Vite preview 构建。Playwright 将同源 /api/ 的 GET 交给 FastAPI TestClient，实际执行应用路由、管理员 LDAP、员工会话验证、数据库查询与返回序列化。管理员使用隔离 OpenLDAP 账号，员工使用隔离内省替身和测试 Cookie。实测 8 个 GET 请求均为 HTTP 200，6 个员工入口和 17 个 owner 入口的菜单与标题一致，1440 下文档无横向溢出。抓取首屏各一张加每项导航共 25 张。该轮运行仅做读取，用例不涵盖生产凭证和真实反代链路。

- [API 状态](evidence/live/api.json) · [逐页执行记录](evidence/browser.txt) · [员工页面](evidence/live/employee.png) · [管理页面](evidence/live/owner.png)
- [正式构建独立截屏](evidence/build) 使用契约样例检查网络失败、表单原因与焦点。[主线](evidence/mainline) 为空集样例。固定 64 幅图使用隔离宿主。以上入口按各自范围统计。

复现时在本机启动前端 production preview，端口 4178。将 Playwright Python 包及 Chromium 安装至独立虚拟环境，下面以 Linux Python 3.12 为例，报告位置需全新。脚本依赖 scripts/test-services.py 生成的本地测试配置。

```sh
PYTHONPATH="$PWD/backend:$PWD/backend/tests:/opt/visual/lib/python3.12/site-packages" BROWSER_REPORT=/tmp/new-live python3 scripts/test-services.py sh -c 'cd backend && uv run --locked pytest -q -s ../tests/visual/live.py'
```
