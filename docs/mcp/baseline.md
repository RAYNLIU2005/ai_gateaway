# 2027-01-02 基线

GitHub HEAD → main b89aec80e2254b700ca51629ab2cd6c8f07ee357，工作区初检干净。data-agent 远端 HEAD b742551a94d13a5c91f9cb7410a756e1b763e625。管理库迁移至 039，原有同号迁移按完整文件名识别。backend/uv.lock、backend/swagger/package-lock.json、frontend/package-lock.json 锁定。交接包 SHA256SUMS 全部校验成功。64 幅图逐条对应 acceptance.csv。

主线由 Vue Router 管理，/sql-analytics、/permission-history、/audit-events、/objects、/gateway-apps、/sql-test、/app-categories 与建议路径不同。原控制台保留真实主体映射、审批、规则、联调、联动筛选和目录管理。A05、A19–A22、R01–07 需单列原控制台功能回归。S04、D03 的演示身份、离线登录和占位地址只在测试宿主出现。

## 冻结契约

员工会话独立于管理员认证。员工只能查看本人，管理记录沿用 owner/operator/approver/auditor，原文、服务变更、直接授权和状态修改仅 owner，移除来源另允许 operator。所有者也不可手工批准企业申请。申请 queued → submitted → approved_pending_grant → effective，终态拒绝、撤回、过期或转人工核对。工具名及输入限制见 gateway/enterprise/tools.py，REST 以 OpenAPI 为准。未配置企业服务时保持关闭。

