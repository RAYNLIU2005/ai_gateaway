# 飞书主体正则对象授权 Implementation Plan

> **历史实施计划**：保留当时的方案或步骤，不作为当前操作说明或待办。现行说明见[文档入口](../../gateway-design.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 OA 已批准的飞书主体规则立即授权已有匹配对象，并由目录扫描持续补齐和撤回规则来源。

**Architecture:** 有界匹配仅用于管理和后台对账；规则、审批、排除、来源均持久化在管理库。执行与 Agent 清单继续读取唯一的逐对象有效授权。

**Tech Stack:** Python, FastAPI, SQLAlchemy, PostgreSQL, Vue, Google RE2.

**Spec:** [设计](../specs/2026-11-30-feishu-regex-object-grants-design.md)

## Global Constraints

- 一条规则限定一个已登记的飞书群或个人、一个应用、一个精确 Schema、一个区分大小写的对象名正则。
- 新增、重启、修改匹配表达式与取消排除走 OA；不允许手工批准。
- 审计与权限同事务；保留明确排除和独立的人工授权；目录失败不动权限。
- 管理和执行双库隔离、业务只读、既有可信 Agent 身份边界保持不变。

### 1. 有界匹配器
- [x] 先用 `backend/tests/test_regex_rules.py` 断言全名、大小写、语法限制和长度，确认缺少实现时失败。
- [x] 添加 `backend/gateway/regex_matcher.py` 和锁定依赖；跑 `make check-backend`，独立提交。

### 2. 来源和对账
- [x] 在真实库测试旧授权保留、已匹配未授权补齐、重叠来源、独立人工来源、全撤销排除及扫描失败不变更。
- [x] 添加管理迁移、运行权限、规则和来源的持久化、共享并发锁；复用 `admin/grant_service.py` 与 `admin/permissions.py` 的人工入口。
- [x] 接入 `catalog.py`，按实际发现快照对账，逐对象写入有效授权和审计。运行 `make check-backend`、`make integration` 后提交。

### 3. 管理 API 与独立 OA 表单
- [x] 先测试预览、角色和 CSRF、OA 待审及不一致终态、迟到与重复终态、版本替换、取消排除的 OA 前置条件。
- [x] 添加配置及管理路由；OA 继续用现有 Feishu 客户端和可信实例校验，以独立规则申请记录保存请求和版本。
- [x] 加契约、权限矩阵及运行手册。运行 `make check-backend`、`make integration` 后提交。

### 4. 管理后台与端到端验证
- [x] 先用 `frontend/tests` 覆盖正则规则 API 与状态显示。
- [x] 在主体管理添加预览、规则和排除操作，在权限详情展示来源。
- [x] 执行 `make check`、`make integration`；验证不改变原有逐对象 SQL 执行、OA 对象审批、双库配置与只读限制后提交。
